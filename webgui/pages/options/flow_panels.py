"""What the Net Premium & Flow panels and Open Interest share: escaping, scales,
paths, label spacing, the session pill and the frame.

The panels themselves are ``net_prem_panel`` (Net Prem), ``flow_view`` (Flow) and
``gamma_oi`` (Open Interest); their common chrome is ``flow_parts`` and their
replay ``flow_replay``.

**Why they are SVG strings in one raw HTML fragment.** Chart, figures, ladder and
board all move together under one cursor and one replay, client-side. As one
fragment the script only ever rewrites text nodes and bar widths on ids it owns;
building the chrome from NiceGUI components would mean reaching into Quasar's DOM.
Raw ``ui.html`` fragments with inline styles are the documented out-of-scope case
for the Tailwind-first standard. The one thing that cannot be inlined, the pulse
keyframes, lives in ``theme.FLOW_KEYFRAMES_CSS``.

**Sanitizer constraint.** ``ui.html`` sanitizes through NiceGUI's bundled
DOMPurify (it monkeypatches ``Element.prototype.setHTML``), whose allowlist is
NOT the native sanitizer's. Notably ``dominant-baseline`` is stripped — the
obvious way to centre SVG ``<text>``, and a defect that cost real time on the
sentiment rings because the server-side string stays correct. So: ``dy`` shifts
(``_BASELINE_DY``), no ``foreignObject``, no ``<filter>``, no ``data-*``
attributes. ``test_flow_panels.py`` pins the whole emitted surface against the
allowlist read out of the shipped bundle.
"""
import datetime as _dt
from zoneinfo import ZoneInfo

from shared import market_calendar as _mc
# A bool would plot as 1.0, and nan/inf survive the JSON round-trip through
# Redis and would render as a break in the line (audit CQ-07).
from shared.numeric import finite as _num

from pages.options import theme as _theme
from pages.options.theme import FLOW_COLORS as C


def _tone(key, alpha):
    """The palette's ``key`` colour at ``alpha``, as ``rgba(r,g,b,a)``.

    Every tint of the call, put and ice colours comes through
    here, so a colour chosen in Settings → Appearance reaches all of them (they
    were ~20 literals until 2026-10-11, and a theme could reach none). ``alpha``
    is TEXT and is pasted as written (".12"), so the shipped palette yields the
    very strings the panels held as literals. A colour a hand-edited file got
    wrong falls back to the shipped one instead of breaking the page."""
    colour = _theme.hex6(C.get(key)) or _theme.hex6(_theme._DEFAULTS["flow"][key])
    r, g, b = (int(colour[i:i + 2], 16) for i in (1, 3, 5))
    return f"rgba({r},{g},{b},{alpha})"


_CT = ZoneInfo("America/Chicago")

# Vertical centring for SVG <text>. See the module docstring — this is the
# pre-dominant-baseline idiom, and it is em-relative so ONE constant serves
# every font size on the panel.
_BASELINE_DY = "0.35em"

# The scale control's event; ``gamma`` checks what it carries.
MODE_EVENT = "fx_net_prem_mode"

# The frame Open Interest wears: the same flat ground as the other two tabs, and
# a hairline round it.
_PANEL_BG = C["ground"]
_PANEL_SHADOW = f"0 0 0 1px {C['rule']}"
_CHIP_BG = _tone("ice", ".035")
_CHIP_RING = f"inset 0 0 0 1px {_tone('ice', '.10')}"


#############################################
# PRIMITIVES
#############################################

def _esc(text):
    """Escape for HTML/SVG text content and attribute values."""
    return (str(text).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def _id(uid):
    """``uid`` reduced to characters legal in a DOM id. Not an escaper — an id
    has no business carrying quotes or markup at all."""
    return "".join(c for c in str(uid or "") if c.isalnum() or c in "_-") or "fx"


def _scale(value, lo, hi, p0, p1):
    """Value in [lo, hi] → pixel in [p0, p1]. A degenerate range pins to the
    midpoint rather than dividing by zero — a flat series is a real reading
    (nothing traded all session), not an error."""
    if hi - lo <= 0:
        return (p0 + p1) / 2.0
    return p0 + (value - lo) / (hi - lo) * (p1 - p0)


def _path(points):
    """``[(x, y), …]`` → an SVG ``d``. "" for fewer than two points: a one-point
    path draws nothing anyway, and emitting ``M`` alone trips strict parsers."""
    if len(points) < 2:
        return ""
    return "M " + " L ".join(f"{x:.1f} {y:.1f}" for x, y in points)


def _text(x, y, body, size, fill, anchor="middle", weight=None, spacing=None,
          family=None, opacity=None, node_id=None):
    extra = "".join([
        f' font-weight="{weight}"' if weight else "",
        f' letter-spacing="{spacing}"' if spacing else "",
        f' fill-opacity="{opacity}"' if opacity is not None else "",
        f' font-family="{family}"' if family else "",
        f' id="{node_id}"' if node_id else "",
    ])
    return (f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}" '
            f'dy="{_BASELINE_DY}" font-size="{size}" '
            f'fill="{fill}"{extra}>{_esc(body)}</text>')


def fmt_time(ts):
    """A collection timestamp as ``HH:MM`` in market (Central) time.

    Explicitly CT rather than the host's local zone: every other time on this
    page — the collection window, the status strip, the flow-alert tape — is
    stated in CT, and a cursor reading in a different zone would be read as the
    same clock.
    """
    v = _num(ts)
    if v is None:
        return "—"
    try:
        return _dt.datetime.fromtimestamp(v, _CT).strftime("%H:%M")
    except (OverflowError, OSError, ValueError):
        return "—"


#############################################
# THE SESSION
#############################################

# A sample older than this is not "live". Collection polls every minute, so
# five minutes is several missed polls rather than one slow tick.
LIVE_MAX_AGE_SEC = 300


def session_pill(times, now=None):
    """``{"text", "short", "live"}`` for the panel's status pill.

    Four honest states, from the newest sample and the session's own close:

    * the last sample is from an earlier date: that session, named;
    * the session has closed: ``Closed 12:00``, however fresh the sample is,
      because collection runs past the close (all afternoon on a half day);
    * a sample within ``LIVE_MAX_AGE_SEC``: live;
    * an older one: the collector has stopped mid-session.
    """
    stamps = [int(t) for t in (times or ()) if _num(t) is not None]
    if not stamps:
        return {"text": "No data", "short": "No data", "live": False}
    newest = max(stamps)
    now_ts = int(now if now is not None else _dt.datetime.now(_CT).timestamp())
    at = _dt.datetime.fromtimestamp(newest, _CT)
    if at.date() != _dt.datetime.fromtimestamp(now_ts, _CT).date():
        from pages import fmt as _fmt_day
        short = _fmt_day.day(at, weekday=True)          # the one day order (audit UI-06)
        return {"text": f"Last session: {short}", "short": short, "live": False}
    close = _mc.session_close_on(at.date())
    if now_ts >= close.timestamp():
        text = f"Closed {close:%H:%M}"
        return {"text": text, "short": text, "live": False}
    if now_ts - newest <= LIVE_MAX_AGE_SEC:
        return {"text": "Live", "short": "Live", "live": True}
    return {"text": f"No reading since {at:%H:%M} CT", "short": f"{at:%H:%M} CT",
            "live": False}


def align_ladder(times, ladder):
    """``[rows or None]``, one entry per flow timestamp.

    The collector writes the ``prem`` row at the SAME snapped boundary as the
    Greek views, so alignment is normally exact. A timestamp with no ladder gets
    None rather than the previous one carried forward: a carried ladder would
    render as a live reading at a time it was never taken.
    """
    by_ts = {}
    for entry in ladder or ():
        if isinstance(entry, dict) and _num(entry.get("ts")) is not None:
            by_ts[int(entry["ts"])] = entry.get("rows") or None
    return [by_ts.get(ts) for ts in times]


#############################################
# DRAWING
#############################################

def ribbon_segments(xs, y_call, y_put):
    """Split the call/put band into runs of one sign, in PIXEL space.

    Returns ``(call_led_paths, put_led_paths)`` — closed polygons, top edge
    forward and bottom edge back. Runs are split AT the crossing (linearly
    interpolated), which is what makes the two fills meet in a point rather than
    overlapping by one sample either side of it. The crossing is the read this
    panel exists for, so an approximate one would blunt exactly the thing it
    is meant to show.

    Pixel y grows downward, so "call-led" (call premium above put) is
    ``y_call < y_put``.
    """
    pos, neg, run, sign = [], [], [], 0

    def _flush():
        if len(run) < 2:
            return
        top = [(x, a) for x, a, _ in run]
        bottom = [(x, b) for x, _, b in run]
        d = (_path(top) + " L " +
             " L ".join(f"{x:.1f} {y:.1f}" for x, y in reversed(bottom)) + " Z")
        (pos if sign > 0 else neg).append(d)

    for i, (x, yc, yp) in enumerate(zip(xs, y_call, y_put)):
        cur = 0 if yc == yp else (1 if yc < yp else -1)
        if run and cur and sign and cur != sign:
            # Interpolate the crossing so both runs terminate on the same point.
            x0, yc0, yp0 = run[-1]
            gap0, gap1 = yp0 - yc0, yp - yc
            t = gap0 / (gap0 - gap1) if (gap0 - gap1) else 0.0
            t = min(1.0, max(0.0, t))
            xm = x0 + (x - x0) * t
            ym = yc0 + (yc - yc0) * t
            run.append((xm, ym, ym))
            _flush()
            run, sign = [(xm, ym, ym)], cur
        elif not sign:
            sign = cur
        run.append((x, yc, yp))
    _flush()
    return pos, neg


def declutter(ys, min_gap=15.0, lo=None, hi=None):
    """Nudge label y positions apart, preserving their ORDER.

    A shared dollar scale routinely stacks several symbols within a pixel of
    zero (measured on the spec's own sample: four of seven inside 40px), so
    without this the terminus labels — which exist to REPLACE the legend —
    overprint into an unreadable smear and the panel loses its only key.

    One forward pass pushing each label below its predecessor, then a backward
    pass to pull the whole block up if it overflowed the bottom. Order is never
    changed: a label that swapped past its neighbour would point at the wrong
    line, which is worse than one sitting slightly off its own.
    """
    if not ys:
        return []
    order = sorted(range(len(ys)), key=lambda i: ys[i])
    placed = [0.0] * len(ys)
    prev = None
    for i in order:
        y = ys[i] if prev is None else max(ys[i], prev + min_gap)
        placed[i] = y
        prev = y
    if hi is not None and prev is not None and prev > hi:
        shift = prev - hi
        for i in order:
            placed[i] -= shift
        if lo is not None and placed[order[0]] < lo:
            # Cannot satisfy both bounds — more labels than room. Pin to the top
            # and let the bottom overflow, which at least keeps the leaders
            # attached to the lines they name.
            bump = lo - placed[order[0]]
            for i in order:
                placed[i] += bump
    return placed
