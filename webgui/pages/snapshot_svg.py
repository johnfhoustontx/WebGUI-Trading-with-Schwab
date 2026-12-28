"""The Symbol Snapshot's four graphics, drawn as SVG from the board's numbers.

The owner's reference board carries these as baked pictures of one symbol on
one day. Here each is drawn from live figures, so any held symbol gets the same
board: the stage (a floor in perspective with a price axis, an upright pane per
level and a bar per expected move or signal), the revenue or performance bars,
the Vol Rank gauge and the flow spheres.

Pure functions: a dict in, one ``<svg>`` string out. A figure that is not a
finite number is left out, never drawn at zero. Every text is escaped. The
strings go into the board's own document, not through ``ui.html``.

Design: docs/plans/2026-12-27-symbol-snapshot-design.md
"""
import re
from html import escape

from pages.options.theme import NEG_HEX, POS_HEX
from shared.numeric import finite

# ── the stage ───────────────────────────────────────────────────────────────
# The projection of the reference board's rendered stage (its own script holds
# this matrix): world (x across the price axis, y into the floor, z up) to clip
# space. The floor spans x and y below; the reference put 355..425 on x -5..5.
_M = ((3.158041, -0.639919, 0.0, 2.368528),
      (0.853753, 4.213326, 6.991624, -1.317377),
      (0.169174, 0.834886, -0.523781, 23.031153))
STAGE_W, STAGE_H = 1080.0, 424.0
_X_HALF = 5.0                    # the floor's half width, in world units
_Y_NEAR, _Y_FAR = -2.2, 2.2
_PANE_TOP = 1.2
_MARGIN = 0.08                   # of the price span, each side
# The card's title sits over the floor's left end, so no pane stands left of
# this world x: the axis is stretched to the left until the lowest level clears it.
_PANE_LEFT = -1.4
# Level labels are one line each, on three fixed lines above the panes: two
# labels closer than the gap across never share a line.
_LABEL_GAP = 150.0
_LABEL_LINES = (40.0, 21.0, 59.0)
_ROW_FIRST, _ROW_STEP = 2.0, 0.85    # where the bars lie, far to near
_ROW_HALF = 0.2
_MAX_BARS = 5
_TICK_STEPS = (1.0, 2.0, 2.5, 5.0)
_MAX_TICKS = 8

_MUTED, _TEXT, _TICK = "#a7b6c0", "#eef4f6", "#c3d0d7"
_PANES = (("put_wall", "Put wall", NEG_HEX), ("flip", "Gamma flip", "#dbe5ea"),
          ("spot", "Last", "#ffffff"), ("call_wall", "Call wall", POS_HEX))
_BAR_FILL = {"move": ("#9fb4c2", "#56697a"), "signal": ("#ffd29a", "#e0761a")}


def shade(colour, amount):
    """``colour`` mixed toward white (``amount`` above 0) or black (below), so
    a gradient's light and dark ends follow the theme's one green and one red
    and the board never names a second pair. A value that is not ``#rrggbb``
    comes back as it was."""
    text = str(colour)
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", text):
        return colour
    target = 255 if amount > 0 else 0
    k = min(1.0, abs(amount))
    return "#" + "".join(
        f"{round(int(text[i:i + 2], 16) * (1 - k) + target * k):02x}" for i in (1, 3, 5))


POS_LIGHT, POS_DARK = shade(POS_HEX, 0.45), shade(POS_HEX, -0.45)
NEG_LIGHT, NEG_DARK = shade(NEG_HEX, 0.45), shade(NEG_HEX, -0.45)


def _project(x, y, z):
    v = (x, y, z, 1.0)
    d = [sum(a * b for a, b in zip(row, v)) for row in _M]
    return ((d[0] / d[2] + 1.0) * 0.5 * STAGE_W,
            (1.0 - d[1] / d[2]) * 0.5 * STAGE_H)


def _points(*xyz):
    return " ".join(f"{px:.1f},{py:.1f}" for px, py in (_project(*p) for p in xyz))


def _n(v):
    return f"{v:.2f}"


def _span(values, pane_low=None):
    """``(mid, half)`` of the price axis: the values with a margin each side,
    stretched left until ``pane_low`` (the lowest level) clears ``_PANE_LEFT``."""
    lo, hi = min(values), max(values)
    if hi - lo <= 0:
        pad = abs(lo) * 0.01 or 1.0
        lo, hi = lo - pad, hi + pad
    pad = (hi - lo) * _MARGIN
    lo, hi = lo - pad, hi + pad
    if pane_low is not None:
        k = -_PANE_LEFT / _X_HALF                      # its share of the half width
        lo = min(lo, (2.0 * pane_low - (1.0 - k) * hi) / (1.0 + k))
    return (lo + hi) / 2.0, (hi - lo) / 2.0


def _ticks(mid, half):
    lo, hi = mid - half, mid + half
    scale = 1.0
    while True:
        for step in (s * scale for s in _TICK_STEPS):
            if (hi - lo) / step <= _MAX_TICKS:
                first = -(-lo // step) * step
                out, t = [], first
                while t <= hi + step * 1e-9:
                    out.append(t)
                    t += step
                return out
        scale *= 10.0
        if scale > 1e12:
            return []


def _tick_text(t):
    return f"{t:,.0f}" if abs(t - round(t)) < 1e-9 else f"{t:,.2f}"


def _text(x, y, text, *, size, fill=_TEXT, anchor="start", weight=None):
    bold = f' font-weight="{weight}"' if weight else ""
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{fill}" '
            f'text-anchor="{anchor}"{bold}>{escape(str(text))}</text>')


def _floor(to_x, ticks):
    out = [f'<polygon points="{_points((-_X_HALF, _Y_NEAR, 0), (_X_HALF, _Y_NEAR, 0), (_X_HALF, _Y_FAR, 0), (-_X_HALF, _Y_FAR, 0))}" '
           f'fill="url(#sn-floor)" stroke="rgba(255,255,255,0.16)" stroke-width="1"/>']
    for i in range(1, 6):
        y = _Y_NEAR + (_Y_FAR - _Y_NEAR) * i / 6.0
        (x0, y0), (x1, y1) = _project(-_X_HALF, y, 0), _project(_X_HALF, y, 0)
        out.append(f'<line x1="{x0:.1f}" y1="{y0:.1f}" x2="{x1:.1f}" y2="{y1:.1f}" '
                   f'stroke="rgba(255,255,255,0.06)" stroke-width="1"/>')
    for t in ticks:
        x = to_x(t)
        (x0, y0), (x1, y1) = _project(x, _Y_NEAR, 0), _project(x, _Y_FAR, 0)
        out.append(f'<line x1="{x0:.1f}" y1="{y0:.1f}" x2="{x1:.1f}" y2="{y1:.1f}" '
                   f'stroke="rgba(255,255,255,0.10)" stroke-width="1"/>')
        lx, ly = _project(x, _Y_NEAR - 0.18, 0)
        out.append(_text(lx, ly + 12, _tick_text(t), size=14, fill=_TICK, anchor="middle"))
    return out


def _bar(i, bar, to_x):
    y = _ROW_FIRST - _ROW_STEP * i
    x0, x1 = to_x(bar["lo"]), to_x(bar["hi"])
    if x1 - x0 < 0.12:                       # a single strike is still a mark
        mid = (x0 + x1) / 2.0
        x0, x1 = mid - 0.06, mid + 0.06
    light, dark = _BAR_FILL.get(bar.get("kind"), _BAR_FILL["move"])
    z = 0.1
    px0, px1 = _project(x0, y, 0)[0], _project(x1, y, 0)[0]
    top = _points((x0, y - _ROW_HALF, z), (x1, y - _ROW_HALF, z),
                  (x1, y + _ROW_HALF, z), (x0, y + _ROW_HALF, z))
    front = _points((x0, y - _ROW_HALF, 0), (x1, y - _ROW_HALF, 0),
                    (x1, y - _ROW_HALF, z), (x0, y - _ROW_HALF, z))
    lx, ly = _project(-_X_HALF - 0.4, y, 0)
    return [f'<g data-bar="{i}" data-x0="{px0:.1f}" data-x1="{px1:.1f}">',
            f'<polygon points="{front}" fill="{dark}"/>',
            f'<polygon points="{top}" fill="{light}" fill-opacity="0.92"/>',
            _text(lx, ly - 3, bar.get("label", ""), size=13.5, fill=_MUTED, anchor="end"),
            _text(lx, ly + 12, bar.get("value", ""), size=15, anchor="end", weight=600),
            '</g>']


def _label_spots(tops):
    """Where each level's label goes, left to right: over its pane, on the
    first of three fixed lines that is clear of the labels already placed. The
    lines are fixed because the panes are not: one farther right stands higher
    on the screen, so a line measured from each pane's top would cross."""
    placed = []
    for x, _top in tops:
        spots = [(x, y) for y in _LABEL_LINES]
        clear = [s for s in spots
                 if all(abs(s[0] - q[0]) >= _LABEL_GAP or s[1] != q[1] for q in placed)]
        placed.append(clear[0] if clear else spots[len(placed) % len(spots)])
    return placed


def _pane(spot, key, label, colour, price, to_x):
    x = to_x(price)
    quad = _points((x, _Y_NEAR, 0), (x, _Y_FAR, 0), (x, _Y_FAR, _PANE_TOP),
                   (x, _Y_NEAR, _PANE_TOP))
    top = _project(x, _Y_FAR, _PANE_TOP)[1]
    tx, ty = spot
    lead = (f'<line x1="{tx:.1f}" y1="{ty + 4:.1f}" x2="{tx:.1f}" y2="{top:.1f}" '
            f'stroke="{colour}" stroke-opacity="0.5" stroke-width="1"/>') if top - ty > 12 else ""
    return [f'<g data-level="{key}" data-x="{_project(x, 0, 0)[0]:.1f}">',
            f'<polygon points="{quad}" fill="{colour}" fill-opacity="0.16" '
            f'stroke="{colour}" stroke-opacity="0.85" stroke-width="1.5"/>', lead,
            f'<text x="{tx:.1f}" y="{ty:.1f}" fill="{colour}" text-anchor="middle">'
            f'<tspan font-size="14">{escape(label)} </tspan>'
            f'<tspan font-size="18" font-weight="600">${price:,.2f}</tspan></text>',
            '</g>']


def stage_svg(stage) -> str:
    """The floor, the price axis, a bar per ``bars`` entry and a pane per level."""
    stage = stage if isinstance(stage, dict) else {}
    levels = stage.get("levels") if isinstance(stage.get("levels"), dict) else {}
    panes = [(key, label, colour, finite(levels.get(key)))
             for key, label, colour in _PANES]
    panes = sorted((p for p in panes if p[3] is not None), key=lambda p: p[3])
    bars = []
    for b in stage.get("bars") or []:
        lo, hi = (finite(b.get("lo")), finite(b.get("hi"))) if isinstance(b, dict) else (None, None)
        if lo is not None and hi is not None:
            bars.append(dict(b, lo=min(lo, hi), hi=max(lo, hi)))
    bars = bars[:_MAX_BARS]
    values = [p[3] for p in panes] + [v for b in bars for v in (b["lo"], b["hi"])]
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {STAGE_W:.0f} {STAGE_H:.0f}" '
           'width="100%" height="100%" preserveAspectRatio="xMidYMid meet">',
           '<defs><linearGradient id="sn-floor" x1="0" y1="0" x2="0" y2="1">'
           '<stop offset="0" stop-color="#1d2832"/><stop offset="1" stop-color="#0c1218"/>'
           '</linearGradient></defs>']
    if values:
        mid, half = _span(values, panes[0][3] if panes else None)

        def to_x(price):
            return (price - mid) / half * _X_HALF

        out += _floor(to_x, _ticks(mid, half))
        for i, bar in enumerate(bars):
            out += _bar(i, bar, to_x)
        spots = _label_spots([_project(to_x(p[3]), _Y_FAR, _PANE_TOP) for p in panes])
        for spot, (key, label, colour, price) in zip(spots, panes):
            out += _pane(spot, key, label, colour, price, to_x)
    else:
        out += _floor(lambda price: 0.0, [])
    out.append('</svg>')
    return "".join(out)


# ── revenue or performance bars ─────────────────────────────────────────────
BARS_W, BARS_H = 296.0, 236.0
_BARS_TOP, _BARS_BOTTOM = 26.0, 206.0        # room for a value above, a label below
_DEPTH = 7.0                                 # the top face's offset


def _upright(i, x, y, w, h, light, dark, current):
    mark = ' data-current="1"' if current else ""
    top = (f"{x:.1f},{y:.1f} {x + _DEPTH:.1f},{y - _DEPTH:.1f} "
           f"{x + w + _DEPTH:.1f},{y - _DEPTH:.1f} {x + w:.1f},{y:.1f}")
    side = (f"{x + w:.1f},{y:.1f} {x + w + _DEPTH:.1f},{y - _DEPTH:.1f} "
            f"{x + w + _DEPTH:.1f},{y + h - _DEPTH:.1f} {x + w:.1f},{y + h:.1f}")
    return (f'<g data-bar="{i}" data-y="{_n(y)}" data-h="{_n(h)}"{mark}>'
            f'<polygon points="{side}" fill="{dark}"/>'
            f'<polygon points="{top}" fill="{light}"/>'
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" fill="{light}" '
            f'fill-opacity="0.82"/></g>')


def bars_svg(left) -> str:
    """Upright bars, one per row: revenue rises from the floor; a performance
    card hangs a fall below the line in the negative colour."""
    left = left if isinstance(left, dict) else {}
    rows = [(b, finite(b.get("amount"))) for b in left.get("bars") or []
            if isinstance(b, dict)]
    rows = [(b, a) for b, a in rows if a is not None]
    signed = left.get("kind") == "performance"
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {BARS_W:.0f} {BARS_H:.0f}" '
           'width="100%" height="100%" preserveAspectRatio="xMidYMid meet">']
    high = max([a for _, a in rows if a > 0], default=0.0)
    low = min([a for _, a in rows if a < 0], default=0.0) if signed else 0.0
    reach = high - low
    if rows and reach > 0:
        room = _BARS_BOTTOM - _BARS_TOP - (18.0 if low < 0 else 0.0)
        base = _BARS_TOP + room * high / reach
        slot = (BARS_W - 16.0) / len(rows)
        width = min(34.0, slot * 0.62)
        out.append(f'<line x1="4" y1="{base:.1f}" x2="{BARS_W - 4:.1f}" y2="{base:.1f}" '
                   'stroke="rgba(255,255,255,0.18)" stroke-width="1"/>')
        for i, (b, amount) in enumerate(rows):
            x = 8.0 + slot * i + (slot - width) / 2.0 - _DEPTH / 2.0
            h = max(1.0, abs(amount) / reach * room) if amount else 1.0
            y = base - h if amount >= 0 else base
            if signed:
                light, dark = (POS_HEX, POS_DARK) if amount >= 0 else (NEG_HEX, NEG_DARK)
            elif b.get("current"):
                light, dark = POS_LIGHT, POS_DARK
            else:
                light, dark = "#a9bac6", "#52626f"
            out.append(_upright(i, x, y, width, h, light, dark, bool(b.get("current"))))
            cx = x + width / 2.0
            value_y = y - _DEPTH - 5.0 if amount >= 0 else y + h + 15.0
            out.append(_text(cx, value_y, b.get("value", ""), size=14, anchor="middle",
                             weight=600))
            out.append(_text(cx, BARS_H - 8.0, b.get("label", ""), size=13, fill=_TICK,
                             anchor="middle"))
    out.append('</svg>')
    return "".join(out)


# ── the Vol Rank gauge ──────────────────────────────────────────────────────
GAUGE_W, GAUGE_H = 236.0, 133.0
_GAUGE_R = 92.0
_GAUGE_LEN = 3.141592653589793 * _GAUGE_R


def gauge_svg(rank) -> str:
    """A half ring filled to ``rank`` percent; an empty ring for no reading."""
    r = finite(rank)
    cx, cy = GAUGE_W / 2.0, 118.0
    arc = f"M {cx - _GAUGE_R:.1f} {cy:.1f} A {_GAUGE_R:.1f} {_GAUGE_R:.1f} 0 0 1 {cx + _GAUGE_R:.1f} {cy:.1f}"
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {GAUGE_W:.0f} {GAUGE_H:.0f}" '
           'width="100%" height="100%" preserveAspectRatio="xMidYMid meet">',
           '<defs><linearGradient id="sn-gauge" x1="0" y1="0" x2="1" y2="0">'
           '<stop offset="0" stop-color="#ffd29a"/><stop offset="1" stop-color="#e0761a"/>'
           '</linearGradient></defs>',
           f'<path d="{arc}" fill="none" stroke="#05080b" stroke-width="20" stroke-linecap="round"/>']
    if r is None:
        out.append(_text(cx, cy - 22, "No reading", size=20, fill=_MUTED, anchor="middle",
                         weight=600))
    else:
        fill = min(100.0, max(0.0, r))
        out.append(f'<path d="{arc}" fill="none" stroke="url(#sn-gauge)" stroke-width="20" '
                   f'stroke-linecap="round" data-fill="{_n(fill)}" '
                   f'stroke-dasharray="{_GAUGE_LEN * fill / 100.0:.1f} {_GAUGE_LEN * 2:.1f}"/>')
        out.append(_text(cx, cy - 24, f"{r:.0f}", size=38, anchor="middle", weight=600))
    out.append(_text(cx, cy - 4, "Vol rank", size=14, fill="#cdd8de", anchor="middle"))
    out.append('</svg>')
    return "".join(out)


# ── the flow spheres ────────────────────────────────────────────────────────
SPHERES_W, SPHERES_H = 266.0, 60.0


def _capped(calls, puts, cap):
    total = calls + puts
    if total <= cap:
        return calls, puts
    shown_puts = round(puts * cap / total)
    if puts and not shown_puts:
        shown_puts = 1
    if calls and shown_puts >= cap:
        shown_puts = cap - 1
    return cap - shown_puts, shown_puts


def spheres_svg(calls, puts, cap=10) -> str:
    """One sphere per alert, calls then puts; past ``cap`` the two sides keep
    their proportion and a side with any alert keeps one sphere."""
    calls, puts = max(0, int(calls or 0)), max(0, int(puts or 0))
    calls, puts = _capped(calls, puts, max(1, int(cap)))
    count = calls + puts
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {SPHERES_W:.0f} {SPHERES_H:.0f}" '
           'width="100%" height="100%" preserveAspectRatio="xMidYMid meet">',
           '<defs>'
           f'<radialGradient id="sn-call" cx="0.35" cy="0.3" r="0.8"><stop offset="0" stop-color="#eafff5"/>'
           f'<stop offset="0.45" stop-color="{POS_HEX}"/><stop offset="1" stop-color="#0d3a28"/></radialGradient>'
           f'<radialGradient id="sn-put" cx="0.35" cy="0.3" r="0.8"><stop offset="0" stop-color="#fff0ee"/>'
           f'<stop offset="0.45" stop-color="{NEG_HEX}"/><stop offset="1" stop-color="#4a1712"/></radialGradient>'
           '</defs>']
    if count:
        step = min(26.0, (SPHERES_W - 40.0) / count)
        radius = min(11.0, step * 0.44)
        start = 20.0 + radius
        for i in range(count):
            side = "call" if i < calls else "put"
            out.append(f'<circle data-side="{side}" cx="{start + step * i:.1f}" '
                       f'cy="{SPHERES_H / 2.0:.1f}" r="{radius:.1f}" fill="url(#sn-{side})"/>')
    out.append('</svg>')
    return "".join(out)
