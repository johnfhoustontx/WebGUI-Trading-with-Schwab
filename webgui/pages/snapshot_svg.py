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
import math
import re
from html import escape

from pages import fmt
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

# The terrain: net dealer gamma as a wire mesh on the far part of the floor,
# price across, days to expiration into the depth, gamma as the height. The
# bars move to the near part, one line each, in their own colour.
_T_NEAR, _T_FAR = 0.0, _Y_FAR        # the depth the mesh covers
_T_TOP = 0.8                         # the height of the largest reading
_T_ROWS = 14                         # depth lines drawn between the two ends
_T_OPACITY = (0.22, 0.42, 0.62, 0.85)    # a line's strength, by its height
_T_ZERO = "#dbe5ea"                  # where the mesh crosses zero
_T_ROW_FIRST, _T_ROW_STEP, _T_ROW_HALF = -0.5, 0.4, 0.12
_T_CHAR = 7.2                       # a label character's width, for fitting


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


def _smooth(net, sigma):
    """``net`` spread by a normal curve ``sigma`` steps wide; as it was at 0."""
    if sigma <= 0:
        return list(net)
    reach = int(3 * sigma)
    weights = [math.exp(-0.5 * (i / sigma) ** 2) for i in range(-reach, reach + 1)]
    total, n = sum(weights), len(net)
    return [sum(net[k + i] * weights[i + reach]
                for i in range(-reach, reach + 1) if 0 <= k + i < n) / total
            for k in range(n)]


def _grid(terrain, to_x):
    """The mesh to draw, or ``None``: world ``xs`` (the price steps inside the
    axis), ``ys`` (``_T_ROWS + 1`` depths from the nearest expiration to the
    farthest) and ``z`` heights, the largest reading at ``_T_TOP``. A depth
    between two expirations is the straight line between them. Anything that
    is not a whole, finite terrain of two expirations or more is ``None``."""
    if not isinstance(terrain, dict):
        return None
    lo, hi = finite(terrain.get("lo")), finite(terrain.get("hi"))
    rows = terrain.get("rows")
    if lo is None or hi is None or hi <= lo or not isinstance(rows, list):
        return None
    sigma = finite(terrain.get("smooth")) or 0.0
    clean = []
    for row in rows:
        net = row.get("net") if isinstance(row, dict) else None
        dte = finite(row.get("dte")) if isinstance(row, dict) else None
        if dte is None or not isinstance(net, list) or len(net) < 2:
            return None
        values = [finite(v) for v in net]
        if None in values or (clean and len(values) != len(clean[0][1])):
            return None
        clean.append((dte, _smooth(values, sigma)))
    clean.sort(key=lambda r: r[0])
    if len(clean) < 2 or clean[-1][0] <= clean[0][0]:
        return None
    n = len(clean[0][1])
    step = (hi - lo) / n
    cols = [(k, to_x(lo + (k + 0.5) * step)) for k in range(n)]
    cols = [(k, x) for k, x in cols if -_X_HALF <= x <= _X_HALF]
    if len(cols) < 2:
        return None
    d0, d1 = clean[0][0], clean[-1][0]
    z, at = [], 0
    for j in range(_T_ROWS + 1):
        d = d0 + (d1 - d0) * j / _T_ROWS
        while at < len(clean) - 2 and clean[at + 1][0] < d:
            at += 1
        (da, a), (db, b) = clean[at], clean[at + 1]
        t = min(1.0, max(0.0, (d - da) / (db - da))) if db > da else 0.0
        z.append([a[k] + (b[k] - a[k]) * t for k, _ in cols])
    peak = max(abs(v) for row in z for v in row)
    if peak <= 0:
        return None
    return {"xs": [x for _, x in cols],
            "ys": [_T_NEAR + (_T_FAR - _T_NEAR) * j / _T_ROWS for j in range(_T_ROWS + 1)],
            "z": [[v / peak * _T_TOP for v in row] for row in z],
            "peak": peak, "d0": d0, "d1": d1}


def _height_at(grid, x):
    """The mesh's height at world ``x`` on its nearest row; 0 outside it."""
    xs, row = grid["xs"], grid["z"][0]
    if not xs[0] <= x <= xs[-1]:
        return 0.0
    for k in range(len(xs) - 1):
        if x <= xs[k + 1]:
            t = (x - xs[k]) / (xs[k + 1] - xs[k])
            return row[k] + (row[k + 1] - row[k]) * t
    return row[-1]


def _seg(a, b):
    return f"M{a[0]:.1f},{a[1]:.1f}L{b[0]:.1f},{b[1]:.1f}"


def _mesh(grid):
    """The wire mesh: green above zero and red below, stronger the farther
    from zero, and a pale line where it crosses zero. Lines of one colour and
    strength share one path, so the drawing stays small."""
    xs, ys, z = grid["xs"], grid["ys"], grid["z"]
    pts = [[_project(x, y, z[j][k]) for k, x in enumerate(xs)] for j, y in enumerate(ys)]
    paths: dict = {}

    def add(j0, k0, j1, k1):
        v = (z[j0][k0] + z[j1][k1]) / 2.0
        level = min(len(_T_OPACITY) - 1, int(abs(v) / _T_TOP * len(_T_OPACITY)))
        paths.setdefault((v >= 0, level), []).append(_seg(pts[j0][k0], pts[j1][k1]))

    zero = []
    for j in range(len(ys)):
        for k in range(len(xs)):
            if k + 1 < len(xs):
                add(j, k, j, k + 1)
            if j + 1 < len(ys):
                add(j, k, j + 1, k)
            if k + 1 < len(xs) and j + 1 < len(ys):
                corners = ((j, k), (j, k + 1), (j + 1, k + 1), (j + 1, k))
                cuts = []
                for (ja, ka), (jb, kb) in zip(corners, corners[1:] + corners[:1]):
                    za, zb = z[ja][ka], z[jb][kb]
                    if (za < 0) != (zb < 0):
                        t = za / (za - zb)
                        cuts.append(_project(xs[ka] + (xs[kb] - xs[ka]) * t,
                                             ys[ja] + (ys[jb] - ys[ja]) * t, 0.0))
                if len(cuts) >= 2:
                    zero.append(_seg(cuts[0], cuts[1]))
    out = [f'<g data-terrain="1" data-rows="{len(ys)}" data-cols="{len(xs)}" fill="none">']
    for (above, level), segs in sorted(paths.items()):
        out.append(f'<path d="{"".join(segs)}" stroke="{POS_HEX if above else NEG_HEX}" '
                   f'stroke-opacity="{_T_OPACITY[level]}" stroke-width="0.8"/>')
    if zero:
        out.append(f'<path data-zero="1" d="{"".join(zero)}" stroke="{_T_ZERO}" '
                   'stroke-opacity="0.75" stroke-width="1.2"/>')
    out.append('</g>')
    return out


def _terrain_axes(grid, stamp):
    """What the depth and the height mean: the two ends of the depth in days
    to expiration, the size of the tallest point, and which scan it is from."""
    out = []
    for depth, days, words in ((_T_NEAR, grid["d0"], " days"),
                               (_T_FAR, grid["d1"], " days to expiration")):
        x, y = _project(_X_HALF + 0.45, depth, 0)
        out.append(_text(x, y + 4, f"{days:.0f}{words}", size=13, fill=_TICK))
    out.append(_text(STAGE_W - 12, STAGE_H - 24,
                     f"Height is net gamma; the tallest point is {fmt.money_short(grid['peak'])}",
                     size=12, fill=_MUTED, anchor="end"))
    if stamp:
        out.append(_text(STAGE_W - 12, STAGE_H - 8, stamp, size=12, fill=_MUTED,
                         anchor="end"))
    return out


def _meteor(spot, key, label, colour, price, to_x, grid):
    """A level as a falling line: a tail that fades in under its label and a
    bright head. A wall's head lands on the mesh, at its peak or its valley;
    the flip's and the price's land on the floor."""
    x = to_x(price)
    height = _height_at(grid, x) if key in ("put_wall", "call_wall") else 0.0
    hx, hy = _project(x, _T_NEAR, height)
    (fx, fy), (nx, ny) = _project(x, _T_NEAR, 0), _project(x, _Y_NEAR, 0)
    tx, ty = spot
    return [f'<g data-level="{key}" data-meteor="1" data-x="{_project(x, 0, 0)[0]:.1f}">',
            f'<linearGradient id="sn-m-{key}" gradientUnits="userSpaceOnUse" '
            f'x1="{tx:.1f}" y1="{ty + 6:.1f}" x2="{hx:.1f}" y2="{hy:.1f}">'
            f'<stop offset="0" stop-color="{colour}" stop-opacity="0.05"/>'
            f'<stop offset="0.6" stop-color="{colour}" stop-opacity="0.5"/>'
            f'<stop offset="1" stop-color="{colour}"/></linearGradient>',
            f'<line x1="{fx:.1f}" y1="{fy:.1f}" x2="{nx:.1f}" y2="{ny:.1f}" '
            f'stroke="{colour}" stroke-opacity="0.3" stroke-width="1"/>',
            f'<path d="M{tx:.1f},{ty + 6:.1f}L{hx:.1f},{hy:.1f}" fill="none" '
            f'stroke="url(#sn-m-{key})" stroke-width="2.2" stroke-linecap="round"/>',
            f'<circle cx="{hx:.1f}" cy="{hy:.1f}" r="9" fill="{colour}" fill-opacity="0.22"/>',
            f'<circle cx="{hx:.1f}" cy="{hy:.1f}" r="4.5" fill="{colour}"/>',
            f'<text x="{tx:.1f}" y="{ty:.1f}" fill="{colour}" text-anchor="middle">'
            f'<tspan font-size="14">{escape(label)} </tspan>'
            f'<tspan font-size="18" font-weight="600">${price:,.2f}</tspan></text>',
            '</g>']


def _bar(i, bar, to_x, terrain=False):
    y = (_T_ROW_FIRST - _T_ROW_STEP * i) if terrain else (_ROW_FIRST - _ROW_STEP * i)
    half = _T_ROW_HALF if terrain else _ROW_HALF
    x0, x1 = to_x(bar["lo"]), to_x(bar["hi"])
    if x1 - x0 < 0.12:                       # a single strike is still a mark
        mid = (x0 + x1) / 2.0
        x0, x1 = mid - 0.06, mid + 0.06
    light, dark = _BAR_FILL.get(bar.get("kind"), _BAR_FILL["move"])
    z = 0.1
    px0, px1 = _project(x0, y, 0)[0], _project(x1, y, 0)[0]
    top = _points((x0, y - half, z), (x1, y - half, z),
                  (x1, y + half, z), (x0, y + half, z))
    front = _points((x0, y - half, 0), (x1, y - half, 0),
                    (x1, y - half, z), (x0, y - half, z))
    lx, ly = _project(-_X_HALF - 0.4, y, 0)
    if terrain:
        # One line, in the bar's own colour, beside the bar on the floor: to
        # its left where the words fit there, else to its right.
        label, value = str(bar.get("label", "")), str(bar.get("value", ""))
        edge = _project(-_X_HALF, y, 0)[0]
        fits = px0 - 10 - (len(label) + len(value) + 1) * _T_CHAR >= edge
        lx, ly = (px0 - 10, _project(x0, y, 0)[1]) if fits else (px1 + 10, _project(x1, y, 0)[1])
        words = [f'<text x="{lx:.1f}" y="{ly + 4:.1f}" fill="{light}" '
                 f'text-anchor="{"end" if fits else "start"}">'
                 f'<tspan font-size="13">{escape(str(bar.get("label", "")))} </tspan>'
                 f'<tspan font-size="13.5" font-weight="600">'
                 f'{escape(str(bar.get("value", "")))}</tspan></text>']
    else:
        words = [_text(lx, ly - 3, bar.get("label", ""), size=13.5, fill=_MUTED, anchor="end"),
                 _text(lx, ly + 12, bar.get("value", ""), size=15, anchor="end", weight=600)]
    return [f'<g data-bar="{i}" data-x0="{px0:.1f}" data-x1="{px1:.1f}">',
            f'<polygon points="{front}" fill="{dark}"/>',
            f'<polygon points="{top}" fill="{light}" fill-opacity="0.92"/>',
            *words, '</g>']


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
    """The floor, the price axis, a bar per ``bars`` entry and a mark per level.

    With a usable ``terrain`` the stage is the gamma mesh: the bars lie in
    front of it and each level is a meteor. Without one it is the flat stage,
    an upright pane per level."""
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

        terrain = stage.get("terrain")
        grid = _grid(terrain, to_x)
        out += _floor(to_x, _ticks(mid, half))
        if grid is not None:
            out += _mesh(grid)
            out += _terrain_axes(grid, terrain.get("stamp"))
        for i, bar in enumerate(bars):
            out += _bar(i, bar, to_x, terrain=grid is not None)
        depth = _T_NEAR if grid is not None else _Y_FAR
        spots = _label_spots([_project(to_x(p[3]), depth, _PANE_TOP) for p in panes])
        for spot, (key, label, colour, price) in zip(spots, panes):
            out += (_meteor(spot, key, label, colour, price, to_x, grid)
                    if grid is not None else _pane(spot, key, label, colour, price, to_x))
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
