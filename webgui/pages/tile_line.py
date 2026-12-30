"""The price line on a Symbol page tile, and the captions under it. Pure.

Two stretches on one price scale: the last finished session in a quiet grey,
then the pre-market, the session or the post-market of now on a raised panel,
green above that session's close and red below it. The dotted rule is the
close; the dot is the newest price. The data is ``market:held_lines``
(``services/market_svc/held_lines.py``).

The drawing is 320 by 64 and scales with the tile, so nothing in it needs
``vector-effect`` (``ui.html`` strips it). It holds numbers and theme colours
only: no text from a feed ever enters the markup.

Design: docs/plans/2026-12-30-symbol-tile-price-line-design.md
"""
from pages import fmt
from pages.fmt import num as _num
from pages.options.theme import NEG_HEX, POS_HEX, THEME

WIDTH, HEIGHT = 320, 64
SPLIT = 200                      # where the right stretch's panel starts
LEFT_END = 190                   # the left line stops short of the panel
_TOP, _BOTTOM = 6, 58            # room for the dot at either edge
# The captions' two columns, in the drawing's own proportions (200 : 120).
CAPTION_COLUMNS = "grid grid-cols-[5fr_3fr]"

_PANEL = THEME["palette"]["btn_bg"]
_QUIET = THEME["palette"]["muted"]
_RULE = THEME["palette"]["icon"]
_TONE_HEX = {"pos": POS_HEX, "neg": NEG_HEX, "flat": _QUIET}
_PHASES = {"pre": "Pre-market", "session": "Today", "post": "Post-market"}


def _tone(move):
    return "flat" if not move else ("pos" if move > 0 else "neg")


def _path(points, colour, width):
    if len(points) < 2:
        return ""
    d = " L".join(f"{x:.1f} {y:.1f}" for x, y in points)
    return (f'<path d="M{d}" fill="none" stroke="{colour}" stroke-width="{width}" '
            'stroke-linejoin="round" stroke-linecap="round"/>')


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


def svg(close, left, right, label):
    """The drawing. ``left`` is prices, evenly spaced; ``right`` is
    ``[(0..1, price)]``. With no ``close`` it is the empty panel."""
    parts = [f'<rect x="{SPLIT}" y="0" width="{WIDTH - SPLIT}" height="{HEIGHT}" '
             f'rx="4" fill="{_PANEL}"/>']
    if close is not None:
        prices = [close, *left, *(p for _x, p in right)]
        low, high = min(prices), max(prices)

        def y(price):
            if high == low:
                return HEIGHT / 2
            return _BOTTOM - (price - low) / (high - low) * (_BOTTOM - _TOP)

        parts.append(f'<path d="M0 {y(close):.1f} L{WIDTH} {y(close):.1f}" '
                     f'stroke="{_RULE}" stroke-width="1" stroke-dasharray="2 4" '
                     'fill="none"/>')
        step = LEFT_END / max(len(left) - 1, 1)
        parts.append(_path([(i * step, y(p)) for i, p in enumerate(left)], _QUIET, 1.5))
        if right:
            colour = _TONE_HEX[_tone(right[-1][1] - close)]
            # The dot's radius is kept inside the panel at the right edge.
            spots = [(SPLIT + x * (WIDTH - SPLIT - 5), y(p)) for x, p in right]
            parts.append(_path(spots, colour, 2))
            x, at = spots[-1]
            parts.append(f'<circle cx="{x:.1f}" cy="{at:.1f}" r="4" fill="{colour}" '
                         f'stroke="{_PANEL}" stroke-width="2"/>')
    return (f'<svg viewBox="0 0 {WIDTH} {HEIGHT}" width="100%" role="img" '
            f'aria-label="{label}">{"".join(parts)}</svg>')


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
        return {"svg": svg(close, left, right, closed + now), "closed": closed,
                "phase": word, "end": end, "end_tone": tone}
