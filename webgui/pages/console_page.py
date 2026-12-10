"""Assembly of the Market Regime Console — the three cards, the regime tile,
and the footer.

Design: docs/design/2026-08-14-market-regime-console/README.md.

The console is the TOP of ``/sentiment``; everything the page had before (the
intraday graphs, the components popup, the status bar, Refresh) survives below
it untouched. ``render()`` returns a handle ``apply()`` repaints: the three
cards and the footer are rebuilt (see ``console_cards`` for why a rebuild
rather than element-level updates), and the regime tile is painted in place,
because it carries state a rebuild would lose (``console_regime``).

Since 2026-12-10 the cards draw the Desk's gauges and the regime block is the
Desk's slab tile with the share table collapsed under it, by request
(docs/plans/2026-12-10-sentiment-dial-tiles-design.md).

Width: the handoff is a fixed 1440px canvas, which this app has no room for
(icon rail + tab strip + ticker). The proportions are kept and capped instead,
so it fills a wide monitor without clipping a narrow window.

⚠ **The console has no header of its own since 2026-09-19** (the consistency
standard, ``docs/plans/2026-09-19-app-ui-consistency-design.md``). It used to
draw a ``MARKET REGIME CONSOLE`` title, a descriptor eyebrow, a pulsing accent
dot and a SESSION / DATA AS OF chip pair; the page kit's header line carries the
name and the Updated stamp for every screen in the app, so all of it went.
:func:`session_label` survived the cut because it says the one thing a stamp
cannot — which session the market is in — and ``sentiment.py`` now shows it on
the page's status line. ``as_of_parts`` did NOT: it was a SECOND freshness rule,
with a 420 s threshold of its own, aging the same view differently from the nav
badge's ``alerts.stale_after``.

The page's own SURFACE went with it: ``SHELL`` carries neither a ground nor the
page padding, because the console sits inside ``kit.page()`` like every other
screen. The CARDS' surface followed in the same phase — see ``console`` for the
app tokens all three console modules share — while the dial's arc, the share
bars, the regime hues and the band colours are untouched, because they are the
data.
"""
import datetime as dt
from zoneinfo import ZoneInfo

from pages import console as K
from pages import console_cards as CARDS
from pages import console_regime as REG
from shared import console_read as _cr  # the console's read, shared with the pushed image
from shared import site_nav  # the one disclaimer (audit UI-17/22)

CT = ZoneInfo("America/Chicago")

# Fluid to the handoff's canvas width, then capped (decision recorded in the
# plan). Everything inside is proportional, so this is the only fixed number.
SHELL = "w-full max-w-[1440px] gap-[22px]"


def session_label(now=None):
    """"US EQUITIES · RTH" / "· EXT" / "· CLOSED", from the shared calendar."""
    try:
        from shared import market_calendar as cal
        now = now or dt.datetime.now(CT)
        if not cal.is_trading_day(now.date()):
            return "US EQUITIES · CLOSED"
        if cal.is_session_open(now):       # ends at a half day's early close
            return "US EQUITIES · RTH"
        if cal.is_extended_hours(now):
            return "US EQUITIES · EXT"
    except Exception:  # noqa: BLE001 — a chip must never break the page.
        return "US EQUITIES"
    return "US EQUITIES · CLOSED"


def close_note(now=None, as_of=None):
    """When a regular-hours-only reading was taken, or "" during regular hours.

    The regime is recomputed on a regular-hours slot and persists overnight, and
    the trend reads regular-hours bars only, so before the open both describe
    the LAST session. On 2026-10-29 at 05:50 CT the console printed the
    previous afternoon's "Firming" over a falling premarket, unlabelled.

    With ``as_of`` (the regime's own stamp) the time is stated exactly:
    "AS OF WED 14:56 CT". Without one (the trend carries none) the calendar
    names the session the bars came from: "AT WED CLOSE". An unreadable
    ``as_of`` falls back to the calendar. Never raises.
    """
    try:
        from shared import market_calendar as cal
        now = now or dt.datetime.now(CT)
        # ``is_session_open``, not ``is_regular_hours``: on a half day the
        # session is over at its early close, and from then on the reading IS
        # that day's close.
        if cal.is_session_open(now):
            return ""
        if isinstance(as_of, str) and as_of:
            try:
                at = dt.datetime.fromisoformat(as_of)
            except ValueError:
                at = None
            if at is not None and at.tzinfo is not None:
                return f"AS OF {at.astimezone(CT):%a %H:%M} CT".upper()
        today = now.astimezone(CT).date()
        if cal.is_trading_day(today) and now >= cal.session_close_on(today):
            day = today
        else:
            day = cal.prev_trading_day(today)
        return f"AT {day:%a} CLOSE".upper()
    except Exception:  # noqa: BLE001 — a label must never break the page.
        return ""


# The one-line reading under the console: leader, margin, dormant bands
# (shared.console_read, which the pushed image prints too).
footer_summary = _cr.footer_summary


# --- render -----------------------------------------------------------------
def render():
    """Build the console shell. Returns the handle ``apply`` repaints:
    ``cards`` (the three cards' row, rebuilt), ``regime`` (the regime tile,
    mounted once — see ``console_regime.mount_regime_tile``) and ``footer``."""
    from types import SimpleNamespace

    from nicegui import ui
    with ui.column().classes(SHELL):
        # 1fr 1fr 1.05fr, stretched so the three cards share a baseline.
        cards = ui.element("div").classes(
            "grid grid-cols-[1fr_1fr_1.05fr] gap-5 w-full items-stretch")
        regime = REG.mount_regime_tile()
        footer = ui.column().classes("w-full gap-0")
    return SimpleNamespace(cards=cards, regime=regime, footer=footer)


def apply(handle, ctx):
    """Repaint the console from ``ctx`` (see ``sentiment._apply``). The cards
    and the footer are rebuilt; the regime tile is painted in place, so its
    sweep and its expander's open/closed state survive a repaint."""
    ctx = ctx or {}
    handle.cards.clear()
    with handle.cards:
        # No header: the page kit's header line carries the name and the
        # Updated stamp (see the module docstring).
        CARDS.render_sentiment_card(
            ctx.get("sent_arcs"), ctx.get("bias"), ctx.get("total"),
            ctx.get("confidence"), ctx.get("bias_picture"),
            close=ctx.get("sentiment_close"), size=ctx.get("size"))
        CARDS.render_trend_card(
            ctx.get("trend_arcs"), ctx.get("trend_short"),
            ctx.get("trend_verdict"), ctx.get("trend_guidance"),
            ctx.get("trend_picture"), close=ctx.get("trend_close"))
        CARDS.render_signals_card(
            ctx.get("signal_rows"), ctx.get("velocity_values"),
            ctx.get("divergence_detail"),
            close=ctx.get("sentiment_close"),
            derived=ctx.get("momentum_derived"),
            momentum_picture=ctx.get("momentum_picture"))
    points = ctx.get("regime_points")
    REG.paint_regime_tile(handle.regime, ctx.get("regime"), points,
                          close=ctx.get("regime_close"))
    handle.footer.clear()
    with handle.footer:
        _footer(points)


def _footer(points):
    """The reading, and the boilerplate, one step apart.

    ⚠ The ONE place the console's ladder does not collapse the way the three
    pages that mount it collapsed theirs. They mapped the console's ``dim``
    step onto the app's faintest and its ``faint`` step onto ``MUTED``, which
    is one step brighter — harmless where the two never meet, and wrong HERE,
    where the summary and the disclaimer sit in one row and were drawn two
    steps apart on purpose. Flipping them would make the boilerplate out-read
    the reading, so the pair keeps its original direction."""
    from nicegui import ui
    with ui.row().classes(
            f"items-center justify-between w-full border-t {K.RULE_STRONG} "
            f"pt-[14px] gap-4"):
        ui.label(footer_summary(points)).classes(
            f"text-[11px] tracking-[.2em] {K.MUTED}")
        ui.label(site_nav.DISCLAIMER_SHORT.upper()).classes(
            f"text-[11px] tracking-[.2em] {K.DIM}")
