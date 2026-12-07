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
# it does not jitter on the browser's one-second tick. ``leading-none`` because an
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


def countdown_target(now):
    """``{"label", "state", "left"}``: the seconds to the close, or to the next open.

    **Every session bound comes from ``shared.market_calendar``** — this
    function contains no time literal and no holiday list, which is the whole
    point of that module. ``is_session_open`` decides which branch runs and
    ``session_close_on`` is the close it counts to, so a half day counts to
    its early close and then to the next open: the same close the
    header's market pill turns to Post-market at (2026-12-06; before that the
    countdown ran on to the regular close). ``next_regular_open`` rolls
    weekends and holidays forward through the shared NYSE calendar.

    ``now`` may be naive; it is then read as CT, the app's trading clock and the
    same rule ``market_calendar`` applies to its own inputs.
    """
    ct = now.astimezone(_CT) if now.tzinfo else now.replace(tzinfo=_CT)
    if _cal.is_session_open(ct):
        return {"label": COUNTDOWN_LABELS["to_close"], "state": "to_close",
                "left": (_cal.session_close_on(ct.date()) - ct).total_seconds()}
    return {"label": COUNTDOWN_LABELS["to_open"], "state": "to_open",
            "left": (_cal.next_regular_open(ct) - ct).total_seconds()}


def countdown_facts(now):
    """``{"label", "text", "state"}`` — time to the close, or to the next open
    (``countdown_target`` as the figure shows it)."""
    t = countdown_target(now)
    return {"label": t["label"], "text": hms(t["left"]), "state": t["state"]}


# The seconds are counted IN THE BROWSER (audit IO-07): the server pushed the
# figure to every tab once a second, on both origins and in hidden tabs. It now
# sends the target instant once, with its own time, and pushes again only when
# the target moves (the bell). One interval per page, idempotent, for every
# figure that carries ``data-ns-clock-target``; the server time corrects for a
# browser clock that is off, measured when a target arrives.
CLOCK_JS = """<script>
window.__nsClock || (window.__nsClock = setInterval(function () {
  document.querySelectorAll('[data-ns-clock-target]').forEach(function (el) {
    var t = +el.dataset.nsClockTarget, s = +el.dataset.nsClockServer;
    if (!t || !s) return;
    if (el.__nsSeen !== t + ':' + s) { el.__nsSeen = t + ':' + s; el.__nsSkew = Date.now() - s; }
    var left = Math.max(0, Math.floor((t - (Date.now() - el.__nsSkew)) / 1000));
    var txt = Math.floor(left / 3600) + ':' + String(Math.floor(left % 3600 / 60)).padStart(2, '0')
              + ':' + String(left % 60).padStart(2, '0');
    if (el.textContent !== txt) el.textContent = txt;
  });
}, 1000));
</script>"""


def mount():
    """Draw the countdown where the caller stands and keep it current.

    Both the caption and the figure move: outside regular hours this counts to
    the next OPEN and inside them to the CLOSE, and a figure without its
    caption would be ambiguous by exactly the amount that matters. Returns
    ``(caption, value)`` labels. A chrome element must never break a page, so
    a failed first read leaves the dash.

    The figure is filled in by the server for the first paint, then counted
    down by ``CLOCK_JS``. Every ``[frame] clock_check_sec`` the server asks the
    calendar for the target again and sends it only when it moved.
    """
    from nicegui import ui
    from pages.options import theme as _theme

    with ui.row().classes(BOX):
        caption = ui.label(COUNTDOWN_LABELS["to_open"]).classes(CAPTION)
        value = ui.label(DASH).classes(VALUE)
    ui.add_body_html(CLOCK_JS)
    sent = {"target": None}

    @guard
    def _check():
        now = datetime.now(_CT)
        t = countdown_target(now)
        target = round(now.timestamp() + t["left"])
        if target == sent["target"]:
            return                      # nothing moved: send nothing
        sent["target"] = target
        caption.text = t["label"]
        value.text = hms(t["left"])
        value.props(f'data-ns-clock-target={target * 1000} '
                    f'data-ns-clock-server={round(now.timestamp() * 1000)}')

    try:
        _check()
    except Exception:  # noqa: BLE001 — chrome must never break a page render.
        pass
    ui.timer(float(_theme.FRAME_CLOCK_CHECK_SEC), _check)
    return caption, value
