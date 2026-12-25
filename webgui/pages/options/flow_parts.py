"""Pieces the Net Premium and Flow panels share: type, inks, the caveat, the
time axis, the close, buttons and the empty state.

Pure string builders, inline styles only: these are raw ``ui.html`` fragments
(see ``flow_panels``' docstring for why, and for what DOMPurify strips).

Design: docs/plans/2026-12-24-net-premium-flow-redesign-design.md
"""
from pages import fmt as _fmt
from pages.options import theme as _theme

from . import flow_panels as _fx
from . import net_prem_model as _m

C = _theme.FLOW_COLORS
INK = _theme.FLOW_INKS
SANS = "'IBM Plex Sans',system-ui,sans-serif"

RAISED = "#1A2030"      # a label or a hover box over the plot
EDGE = "#2A3244"        # a control's outline
TRACK = "#161C29"       # behind a bar
SHADE = "#10141F"       # the plot after the close

CAVEAT = ("Today's option volume at current prices, calls minus puts. It moves "
          "with the stock's price, and it is not net buying.")

REPLAY_LABEL, STOP_LABEL = "Replay session", "Stop"
PLAY_ICON, STOP_ICON = "M2 1v10l9-5z", "M2 2h8v8h-8z"

BUTTON = ("font:inherit;color:inherit;background:none;border:0;padding:0;"
          "cursor:pointer;")
PANEL = (f"font:400 13px/1.4 {SANS};font-variant-numeric:tabular-nums;"
         f"color:{C['ink']};background:{C['ground']};width:100%;"
         f"display:flex;flex-wrap:wrap;align-items:stretch")
MAIN = "flex:999 1 560px;min-width:0;box-sizing:border-box;padding:20px 24px 22px"


def side(px):
    """The right-hand column at ``px`` wide; it wraps under the main one."""
    return (f"flex:1 0 {px}px;max-width:100%;box-sizing:border-box;"
            f"padding:20px 20px 22px;border-left:1px solid {C['rule']};"
            f"background:{C['ground_board']}")


SIDE = side(336)
H3 = "margin:0;font-size:15px;line-height:1.3;font-weight:600;letter-spacing:0"

esc = _fx._esc
CHART_WIDE = 860        # each chart's view box width
CHART_MIN = 600         # px: under this the chart scrolls sideways, never shrinks


def text(x, y, body, *, size=12, fill=None, anchor="start", weight=None, node_id=None):
    """SVG text in the panels' face, centred on ``y``."""
    return _fx._text(x, y, body, size, fill or C["ink_3"], anchor=anchor,
                     weight=weight, family=SANS, node_id=node_id)


def _tenths(v):
    """Tenths of a unit as SVG's shortest number: ``15`` -> ``1.5``, ``-3`` -> ``-.3``."""
    whole, tenth = divmod(abs(v), 10)
    text = f"{whole or ''}{'.' + str(tenth) if tenth else ''}" or "0"
    return f"-{text}" if v < 0 else text


def trace(xs, ys):
    """One line as path data, a gap where ``y`` is ``None``.

    Relative steps between points already rounded to a tenth, so no error adds up;
    written this way a session's line costs about half of absolute pairs."""
    out, run = [], []
    for x, y in [*zip(xs, ys), (None, None)]:
        if y is not None:
            run.append((round(x * 10), round(y * 10)))
            continue
        if len(run) > 1:
            (x0, y0), steps = run[0], []
            for (ax, ay), (bx, by) in zip(run, run[1:]):
                for step in (_tenths(bx - ax), _tenths(by - ay)):
                    steps.append(step if step[0] == "-" or not steps else f" {step}")
            out.append(f"M{_fmt.plain(x0 / 10)} {_fmt.plain(y0 / 10)}l{''.join(steps)}")
        run = []
    return "".join(out)


def rule(x0, x1, y, colour, node_id=None, dash=None, width=1):
    extra = (f' id="{node_id}"' if node_id else "") + (
        f' stroke-dasharray="{dash}"' if dash else "")
    return (f'<line x1="{x0:.1f}" y1="{y:.1f}" x2="{x1:.1f}" y2="{y:.1f}" '
            f'stroke="{colour}" stroke-width="{width}"{extra}></line>')


def time_marks(times, xs, min_gap=58):
    """``[(x, "HH:MM")]``: the first reading, each whole hour, the last. An hour
    too close to either end is left out."""
    if not times:
        return []
    labels = [_fx.fmt_time(ts) for ts in times]
    ends = [(xs[0], labels[0])]
    if len(times) > 1:
        ends.append((xs[-1], labels[-1]))
    inner = [(xs[i], labels[i][:2] + ":00") for i in range(1, len(times) - 1)
             if labels[i][:2] != labels[i - 1][:2]]
    out = []
    for x, label in inner:
        near = [e[0] for e in ends] + [p[0] for p in out]
        if all(abs(x - other) >= min_gap for other in near):
            out.append((x, label))
    return [ends[0], *out, *ends[1:]]


def time_axis(times, xs, y):
    marks = time_marks(times, xs)
    last = len(marks) - 1
    return "".join(
        text(x, y, label, anchor="start" if i == 0 else "end" if i == last else "middle")
        for i, (x, label) in enumerate(marks))


def close_mark(times, xs):
    """``(x, "Closed 12:00")`` when readings run past the close, else ``None``."""
    if not times:
        return None
    close = _m.close_of(times[-1])
    if close is None or times[-1] <= close:
        return None
    i = next(i for i, ts in enumerate(times) if ts >= close)
    return xs[i], f"Closed {_fx.fmt_time(close)}"


def close_shade(mark, x1, y0, y1):
    if not mark:
        return ""
    x, _label = mark
    return (f'<rect x="{x:.1f}" y="{y0}" width="{x1 - x:.1f}" height="{y1 - y0}" '
            f'fill="{SHADE}"></rect>')


def close_label(mark, x1, y):
    """Inside the shade when it fits, else just left of it."""
    if not mark:
        return ""
    x, label = mark
    inside = x1 - x >= 90
    return text(x + 8 if inside else x - 6, y, label, anchor="start" if inside else "end")


def headline(uid, title, detail, *, right="", caveat=CAVEAT):
    """The conclusion, the sentence under it, and the caveat, always on screen."""
    return (f'<div style="display:flex;flex-wrap:wrap;justify-content:space-between;'
            f'align-items:flex-start;gap:6px 20px">'
            f'<h2 id="{uid}-title" style="margin:0;font-size:20px;line-height:1.25;'
            f'font-weight:600;letter-spacing:-.01em;color:{C["ink"]}">{esc(title)}</h2>'
            f'{right}</div>'
            f'<p id="{uid}-detail" style="margin:4px 0 0;color:{C["ink_2"]}">'
            f'{esc(detail)}</p>'
            f'<p style="margin:3px 0 0;color:{C["ink_3"]}">{esc(caveat)}</p>')


def status(pill):
    """The feed's state. Only a live one is green and pulses."""
    live = pill["live"]
    dot = C["live"] if live else C["ink_3"]
    return (f'<span style="display:inline-flex;align-items:center;gap:7px;'
            f'white-space:nowrap;font-size:12px;line-height:25px;color:{C["ink_2"]}">'
            f'<span{" class=" + chr(34) + "fx-pulse" + chr(34) if live else ""} '
            f'style="width:7px;height:7px;border-radius:50%;background:{dot}"></span>'
            f'{esc(pill["text"])}</span>')


def replay_button(uid):
    return (f'<button type="button" id="{uid}-play" style="{BUTTON}display:inline-flex;'
            f'align-items:center;gap:8px;padding:0 12px;min-height:32px;'
            f'border-radius:6px;border:1px solid {EDGE};font-weight:500;'
            f'color:{C["ink"]}"><svg width="12" height="12" viewBox="0 0 12 12" '
            f'aria-hidden="true"><path id="{uid}-icon" d="{PLAY_ICON}" '
            f'fill="{C["ink"]}"></path></svg><span id="{uid}-word">'
            f'{REPLAY_LABEL}</span></button>')


def moving_edge(uid, y0, y1):
    """The replay's moving edge and its time, hidden until a replay runs."""
    return (f'<line id="{uid}-edge" x1="0" y1="{y0}" x2="0" y2="{y1}" '
            f'stroke="{C["rule_zero"]}" stroke-width="1" style="display:none"></line>'
            + text(0, y0 + 14, "", size=20, fill=C["ink"], weight=600,
                   node_id=f"{uid}-clock"))


def chart_box(uid, svg):
    """The chart at no less than ``CHART_MIN``, with the hover box over it. On a
    phone it scrolls sideways (``-side``; the script opens it on the latest reading)."""
    return (f'<div id="{uid}-side" style="overflow-x:auto;margin-top:12px"><div style="position:relative;'
            f'min-width:{CHART_MIN}px">{svg}'
            f'<div id="{uid}-tip" style="display:none;position:absolute;pointer-events:none;'
            f'min-width:150px;padding:9px 12px;background:{RAISED};border:1px solid {EDGE};'
            f'border-radius:6px;font-size:13px"></div></div></div>')


class LastFew:
    """What was built from the last few payloads, so every page open on one
    process shares ONE build of each. A payload is matched by identity, which
    ``bus_client.read_shared`` keeps for as long as its version stands. What
    comes back is shared too: treat it as read-only."""

    def __init__(self, keep):
        self._keep, self._held = keep, []

    def get(self, source, key, build):
        for held, held_key, made in self._held:
            if held is source and held_key == key:
                return made
        made = build()
        self._held = [(source, key, made), *self._held][:self._keep]
        return made


#############################################
# FLOW ALERTS: A CELL AND AN ESTIMATE
#############################################

STRENGTHS = (.15, .3, .45, .7, 1.0)     # the last three are one, two, three or more


def _mix(colour, share):
    """``share`` of ``colour`` over the panel's ground, as a hex."""
    top, under = _theme.hex_rgb(_theme.hex6(colour)), _theme.hex_rgb(C["ground_board"])
    return "#" + "".join(f"{round(t * share + u * (1 - share)):02x}"
                         for t, u in zip(top, under))


def cell_tone(calls, hedging, puts, inks=INK):
    """How a grid cell looks: ``{"background", "ink", "shadow"}``.

    The fill is split in proportion, calls then hedging then puts, and gets
    stronger with the count. The number is black or white, whichever reads better
    on every fill under it; when neither reaches 4.5:1 on all of them the cell
    drops a strength. The edge lines (calls on top, puts at the bottom) tell the
    side without the colour."""
    total = calls + hedging + puts
    parts = [(n, colour) for n, colour in ((calls, inks["call_fill"]), (hedging, C["ink_3"]),
                                           (puts, inks["put_fill"])) if n]
    for step in range(min(total, 3) + 1, -1, -1):
        fills = [_mix(colour, STRENGTHS[step]) for _n, colour in parts]
        worst = {ink: min(_theme.contrast_ratio(ink, f) for f in fills)
                 for ink in ("#ffffff", "#000000")}
        ink = max(worst, key=worst.get)
        if worst[ink] >= 4.5:
            break
    if len(fills) == 1:
        background = fills[0]
    else:
        stops, at = [], 0
        for i, ((n, _c), fill) in enumerate(zip(parts, fills)):
            start = "" if i == 0 else f" {at / total * 100:.4g}%"
            at += n
            end = "" if i == len(fills) - 1 else f" {at / total * 100:.4g}%"
            stops += [f"{fill}{start}{end}"]
        background = f"linear-gradient(90deg,{','.join(stops)})"
    shadow = ",".join(f"inset 0 {y}px {C['ink']}" for n, y in ((calls, 2), (puts, -2)) if n)
    return {"background": background, "ink": ink, "shadow": shadow}


def estimate_text(share):
    """All three shares in words, unknown included."""
    return (f"bought {share['bought'] * 100:.1f}%, sold {share['sold'] * 100:.1f}%, "
            f"unknown {share['unlabelled'] * 100:.1f}%")


def estimate_bar(share, height=8):
    """``flow.shares``' result as one bar: bought, sold, unknown. Not green and
    red: these are amounts, not directions. ``height`` 0 leaves it to the page."""
    if share is None:
        return ""
    a = share["bought"] * 100
    b = a + share["sold"] * 100
    size = f"height:{height}px;" if height else ""
    return (f'<div role="img" aria-label="Estimate: {estimate_text(share)}" '
            f'style="{size}background:linear-gradient(90deg,{C["ink"]} {a:.1f}%,'
            f'{C["ink_3"]} 0 {b:.1f}%,{TRACK} 0)"></div>')


def empty_box(message):
    return (f'<div style="margin-top:12px;min-height:220px;display:flex;'
            f'align-items:center;justify-content:center;border:1px solid {C["rule"]};'
            f'border-radius:6px;color:{C["ink_2"]};padding:24px;text-align:center">'
            f'{esc(message)}</div>')
