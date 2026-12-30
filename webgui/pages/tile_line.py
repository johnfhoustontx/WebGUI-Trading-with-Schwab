"""The price line on a Symbol page tile, and the captions under it. Pure.

Two stretches on one price scale: the last finished session in a quiet grey,
then the pre-market, the session or the post-market of now on a raised panel,
green above that session's close and red below it. The dotted rule is the
close; the dot is the newest price. Each stretch is filled down (or up) to the
rule and its line is raised: a darker copy under it, a shadow, a thin highlight
along the top. The data is ``market:held_lines``
(``services/market_svc/held_lines.py``).

The drawing is 320 by 64 and scales with the tile, so nothing in it needs
``vector-effect`` (``ui.html`` strips it). It holds numbers and theme colours
only: no text from a feed ever enters the markup. An SVG id belongs to the whole
page, so every tile's gradients and filter carry an id of their own; a shared
one would paint each tile with the first tile's colours.

Design: docs/plans/2026-12-30-symbol-tile-price-line-design.md
"""
import zlib

from pages import fmt
from pages.fmt import num as _num
from pages.options.theme import NEG_HEX, POS_HEX, THEME

WIDTH, HEIGHT = 320, 64
SPLIT = 200                      # where the right stretch's panel starts
LEFT_END = 190                   # the left line stops short of the panel
_TOP, _BOTTOM = 6, 58            # room for the dot at either edge
# The captions' two columns, in the drawing's own proportions (200 : 120); the
# right one widens rather than break "Post-market +1.43%" over two lines.
CAPTION_COLUMNS = "grid grid-cols-[minmax(0,1fr)_minmax(37.5%,max-content)] gap-x-0"

_PANEL = THEME["palette"]["btn_bg"]
_QUIET = THEME["palette"]["muted"]
_RULE = THEME["palette"]["icon"]
_TONE_HEX = {"pos": POS_HEX, "neg": NEG_HEX, "flat": _QUIET}


def _mix(colour, other, share):
    """``colour`` moved ``share`` of the way to ``other``; both ``#rrggbb``."""
    pairs = ((int(colour[i:i + 2], 16), int(other[i:i + 2], 16)) for i in (1, 3, 5))
    return "#" + "".join(f"{round(a + (b - a) * share):02x}" for a, b in pairs)


# The highlight and the shaded side of each tone, from the tone itself, so the
# operator's profit and loss colours carry through.
_LIGHT = {tone: _mix(hx, "#ffffff", 0.72) for tone, hx in _TONE_HEX.items()}
_DARK = {tone: _mix(hx, "#000000", 0.62) for tone, hx in _TONE_HEX.items()}
_QUIET_LIGHT = THEME["palette"]["text"]
_PHASES = {"pre": "Pre-market", "session": "Today", "post": "Post-market"}


def _tone(move):
    return "flat" if not move else ("pos" if move > 0 else "neg")


def _d(points):
    return "M" + " L".join(f"{x:.1f} {y:.1f}" for x, y in points)


def _raised(points, colour, light, width, uid):
    """The line with its shadow, and the thin highlight along its top."""
    if len(points) < 2:
        return ""
    ends = 'fill="none" stroke-linejoin="round" stroke-linecap="round"'
    return (f'<path d="{_d(points)}" {ends} stroke="{colour}" stroke-width="{width}" '
            f'filter="url(#{uid}-lift)"/>'
            f'<path d="{_d([(x, y - 0.75) for x, y in points])}" {ends} '
            f'stroke="{light}" stroke-width="0.7" stroke-opacity="0.8"/>')


def _filled(points, base, gradient):
    """The area between the line and the close."""
    if len(points) < 2:
        return ""
    area = [(points[0][0], base), *points, (points[-1][0], base)]
    return f'<path d="{_d(area)} Z" fill="url(#{gradient})"/>'


def _fade(gradient, colour, base, reach, strong, faint):
    """A fill that is strongest ``reach`` away from the close, on either side of
    it, and all but gone at it."""
    return (f'<linearGradient id="{gradient}" gradientUnits="userSpaceOnUse" x1="0" '
            f'x2="0" y1="{base - reach:.1f}" y2="{base:.1f}" spreadMethod="reflect">'
            f'<stop offset="0" stop-color="{colour}" stop-opacity="{strong}"/>'
            f'<stop offset="1" stop-color="{colour}" stop-opacity="{faint}"/>'
            '</linearGradient>')


def _lift(uid):
    """The raised look: the line, a dark copy just under it, a soft shadow."""
    return (f'<filter id="{uid}-lift" filterUnits="userSpaceOnUse" x="-10" y="-10" '
            f'width="{WIDTH + 20}" height="{HEIGHT + 26}">'
            '<feOffset in="SourceAlpha" dy="5" result="o"/>'
            '<feGaussianBlur in="o" stdDeviation="3" result="b"/>'
            '<feFlood flood-color="#000000" flood-opacity="0.85"/>'
            '<feComposite in2="b" operator="in" result="s"/>'
            '<feOffset in="SourceGraphic" dy="2.5" result="d"/>'
            '<feColorMatrix in="d" type="matrix" result="k" values="0.3 0 0 0 0 '
            '0 0.3 0 0 0 0 0 0.3 0 0 0 0 0 1 0"/>'
            '<feMerge><feMergeNode in="s"/><feMergeNode in="k"/>'
            '<feMergeNode in="SourceGraphic"/></feMerge></filter>')


def _ball(uid, tone):
    """The newest price's dot, lit from the top left."""
    return (f'<radialGradient id="{uid}-dot" cx="35%" cy="30%" r="75%">'
            '<stop offset="0" stop-color="#ffffff"/>'
            f'<stop offset="0.2" stop-color="{_LIGHT[tone]}"/>'
            f'<stop offset="0.5" stop-color="{_TONE_HEX[tone]}"/>'
            f'<stop offset="1" stop-color="{_DARK[tone]}"/></radialGradient>')


def _numbers(values):
    return [v for v in (_num(p) for p in values) if v is not None] \
        if isinstance(values, list) else []


def _right(values):
    out = []
    for pair in values if isinstance(values, list) else []:
        x, p = (_num(pair[0]), _num(pair[1])) \
            if isinstance(pair, (list, tuple)) and len(pair) == 2 else (None, None)
        if x is not None and p is not None and 0 <= x <= 1:
            out.append((x, p))
    return out


def svg(close, left, right, label, uid="line"):
    """The drawing. ``left`` is prices, evenly spaced; ``right`` is
    ``[(0..1, price)]``. With no ``close`` it is the empty panel. ``uid`` is the
    tile's own prefix for its gradient and filter ids."""
    defs, parts = "", [
        f'<rect x="{SPLIT}" y="0" width="{WIDTH - SPLIT}" height="{HEIGHT}" '
        f'rx="4" fill="{_PANEL}"/>']
    if close is not None:
        prices = [close, *left, *(p for _x, p in right)]
        low, high = min(prices), max(prices)

        def y(price):
            if high == low:
                return HEIGHT / 2
            return _BOTTOM - (price - low) / (high - low) * (_BOTTOM - _TOP)

        base = y(close)
        step = LEFT_END / max(len(left) - 1, 1)
        before = [(i * step, y(p)) for i, p in enumerate(left)]
        # The dot and its rim are kept inside the panel at the right edge.
        now = [(SPLIT + x * (WIDTH - SPLIT - 7), y(p)) for x, p in right]
        tone = _tone(right[-1][1] - close) if right else "flat"
        colour = _TONE_HEX[tone]
        # The right fill fades over its own height, so a quiet pre-market is
        # as readable as a wide one.
        reach = max((abs(at - base) for _x, at in now), default=0) + 3
        defs = (_lift(uid)
                + _fade(f"{uid}-before", _QUIET, base, max(base, HEIGHT - base), 0.62, 0.03)
                + (_fade(f"{uid}-now", colour, base, reach, 0.8, 0.04)
                   + _ball(uid, tone) if now else ""))
        parts += [
            _filled(before, base, f"{uid}-before"), _filled(now, base, f"{uid}-now"),
            f'<path d="M0 {base:.1f} L{WIDTH} {base:.1f}" stroke="{_RULE}" '
            'stroke-width="1" stroke-dasharray="2 4" fill="none"/>',
            _raised(before, _QUIET, _QUIET_LIGHT, 1.5, uid),
            _raised(now, colour, _LIGHT[tone], 2, uid)]
        if now:
            x, at = now[-1]
            parts.append(f'<circle cx="{x:.1f}" cy="{at:.1f}" r="5.5" '
                         f'fill="url(#{uid}-dot)" stroke="{_PANEL}" stroke-width="1.5" '
                         f'filter="url(#{uid}-lift)"/>')
    return (f'<svg viewBox="0 0 {WIDTH} {HEIGHT}" width="100%" overflow="visible" '
            f'role="img" aria-label="{label}">'
            f'{f"<defs>{defs}</defs>" if defs else ""}{"".join(parts)}</svg>')


class Lines:
    """The view, read once for a whole grid of tiles."""

    def __init__(self, view):
        view = view if isinstance(view, dict) else {}
        lines = view.get("lines")
        self._lines = lines if isinstance(lines, dict) else {}
        self._phase = view.get("phase") if view.get("phase") in _PHASES else None
        ends = view.get("ends")
        self._ends = ends if isinstance(ends, str) else ""

    def of(self, symbol) -> dict:
        """``{"svg", "closed", "phase", "end", "end_tone"}`` for one tile. The
        end caption is the time the stretch ends (Central), and after the close
        the post-market move, which the day change beside the price is not."""
        line = self._lines.get(symbol)
        line = line if isinstance(line, dict) else {}
        close = _num(line.get("close"))
        if close is None or close <= 0 or self._phase is None:
            return {"svg": svg(None, [], [], "No price line yet"), "closed": "",
                    "phase": "", "end": "", "end_tone": "flat"}
        left, right = _numbers(line.get("left")), _right(line.get("right"))
        word, end, tone = _PHASES[self._phase], self._ends, "flat"
        if self._phase == "post":
            move = (right[-1][1] / close - 1) * 100 if right else None
            end = "" if move is None else fmt.pct(move, signed=True)
            tone = _tone(move)
        closed = f"Closed at {fmt.price(close)}"
        now = f", {word.lower()} {fmt.price(right[-1][1])}" if right else ""
        # A digest, not the symbol: "$SPX" and "/ES" cannot stand in url(#...).
        uid = f"tl{zlib.crc32(str(symbol).encode()):08x}"
        return {"svg": svg(close, left, right, closed + now, uid), "closed": closed,
                "phase": word, "end": end, "end_tone": tone}
