"""A half-circle gauge drawn as one SVG: five labelled segments, a chrome
bezel, a needle, and optional rim markers.

The Desk's top strip, ``/sentiment``'s cards and the pushed Market Snapshot
image draw them (``shared.desk_gauges``; in ``shared/`` since 2026-12-10). PURE: ``gauge_svg`` returns a string and decides
nothing - where the needle points and what each segment is called are the
caller's, so this module knows no market vocabulary.

Mounted with ``ui.html``, which sanitizes through DOMPurify. Every tag and
attribute here is on the shipped allow-list (``tests/test_gauge3d.py`` reads the
bundled copy): gradients, ``filter`` / ``feDropShadow`` and ``transform`` are
kept; ``dominant-baseline`` is stripped, so text is centred with ``dy``.

The 3D look is the operator's design (2026-11-30, from a reference image):
shaded and glossed segments, a dark dome, a tapered needle on a metal hub.
"""
import math

# Segment tones, left-to-right on a "bad to good" gauge: (base, dark, light,
# label). A data-driven colour map, fixed per tone; never built at runtime.
TONES = {
    "red": ("#e03a32", "#8f1712", "#ff6a60", "#ffffff"),
    "orange": ("#f58a1f", "#a8520a", "#ffb056", "#ffffff"),
    "yellow": ("#f7cf2f", "#b08a0c", "#ffe678", "#161616"),
    "lime": ("#a6d640", "#63891a", "#cbef74", "#161616"),
    "green": ("#43b84a", "#1f6f24", "#7be07f", "#0d200e"),
}
BAD_TO_GOOD = ("red", "orange", "yellow", "lime", "green")

# Geometry, in viewBox units. One box for every gauge, so four gauges in a row
# are the same size whether or not one carries rim markers.
VIEW_W, VIEW_H = 248, 138
CX, CY = 124.0, 118.0
R_OUT, R_IN, R_LABEL = 90.0, 50.0, 70.0
NEEDLE_LEN, NEEDLE_HALF, NEEDLE_TAIL = 82.0, 7.0, 10.0
SWEEP = 180.0

# A label line longer than this many characters is set one size down so it
# stays inside its 36-degree segment (about 44 units of arc at R_LABEL).
LABEL_SIZE, LABEL_SIZE_LONG, LABEL_LONG_AT = 10.5, 9.5, 8


def _n(v):
    return f"{v:.2f}"


def _pt(r, deg):
    a = math.radians(deg)
    return CX + r * math.cos(a), CY - r * math.sin(a)


def _esc(text):
    return (str(text).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def fraction(v):
    """A needle position clamped to 0..1, or None for no reading. A bool is
    not a position; a NaN is not one either."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    if not math.isfinite(v):
        return None
    return max(0.0, min(1.0, float(v)))


def label_lines(label):
    """A segment label as one or two lines: two words stack."""
    words = str(label or "").split()
    if len(words) <= 1:
        return words or [""]
    return [words[0], " ".join(words[1:])]


def _defs(uid):
    out = []
    for name, (base, dark, light, _label) in TONES.items():
        out.append(
            f'<radialGradient id="{uid}-{name}" gradientUnits="userSpaceOnUse" '
            f'cx="{_n(CX)}" cy="{_n(CY)}" r="{_n(R_OUT)}">'
            f'<stop offset="0.55" stop-color="{dark}"/>'
            f'<stop offset="0.66" stop-color="{base}"/>'
            f'<stop offset="0.86" stop-color="{light}"/>'
            f'<stop offset="0.95" stop-color="{base}"/>'
            f'<stop offset="1" stop-color="{dark}"/></radialGradient>')
    out.append(
        f'<linearGradient id="{uid}-bezel" x1="0" y1="0" x2="0" y2="1">'
        '<stop offset="0" stop-color="#f4f6f8"/>'
        '<stop offset="0.35" stop-color="#8d939b"/>'
        '<stop offset="0.7" stop-color="#3b3f45"/>'
        '<stop offset="1" stop-color="#9aa0a8"/></linearGradient>')
    out.append(
        f'<radialGradient id="{uid}-dome" gradientUnits="userSpaceOnUse" '
        f'cx="{_n(CX)}" cy="{_n(CY - 18)}" r="62">'
        '<stop offset="0" stop-color="#3c3f45"/>'
        '<stop offset="0.7" stop-color="#1b1c20"/>'
        '<stop offset="1" stop-color="#0c0c0e"/></radialGradient>')
    out.append(
        f'<linearGradient id="{uid}-gloss" x1="0" y1="0" x2="0" y2="1">'
        '<stop offset="0" stop-color="#ffffff" stop-opacity="0.42"/>'
        '<stop offset="1" stop-color="#ffffff" stop-opacity="0"/>'
        '</linearGradient>')
    out.append(
        f'<radialGradient id="{uid}-hub" cx="0.35" cy="0.3" r="0.8">'
        '<stop offset="0" stop-color="#fafafa"/>'
        '<stop offset="0.45" stop-color="#9aa0a8"/>'
        '<stop offset="1" stop-color="#26282c"/></radialGradient>')
    out.append(
        f'<linearGradient id="{uid}-needle" x1="0" y1="0" x2="1" y2="1">'
        '<stop offset="0" stop-color="#4a4d52"/>'
        '<stop offset="0.5" stop-color="#0d0d0f"/>'
        '<stop offset="1" stop-color="#2a2c30"/></linearGradient>')
    out.append(
        f'<linearGradient id="{uid}-base" x1="0" y1="0" x2="0" y2="1">'
        '<stop offset="0" stop-color="#5a5e65"/>'
        '<stop offset="0.5" stop-color="#1c1d21"/>'
        '<stop offset="1" stop-color="#3a3d43"/></linearGradient>')
    out.append(
        f'<filter id="{uid}-shadow" x="-30%" y="-30%" width="160%" height="160%">'
        '<feDropShadow dx="1.5" dy="2.5" stdDeviation="2" flood-color="#000000" '
        'flood-opacity="0.65"/></filter>')
    return "".join(out)


def _segment(uid, i, n, tone):
    a0 = SWEEP - (SWEEP / n) * i
    a1 = SWEEP - (SWEEP / n) * (i + 1)
    x0, y0 = _pt(R_OUT, a0)
    x1, y1 = _pt(R_OUT, a1)
    x2, y2 = _pt(R_IN, a1)
    x3, y3 = _pt(R_IN, a0)
    return (f'<path d="M {_n(x0)} {_n(y0)} A {_n(R_OUT)} {_n(R_OUT)} 0 0 1 '
            f'{_n(x1)} {_n(y1)} L {_n(x2)} {_n(y2)} A {_n(R_IN)} {_n(R_IN)} '
            f'0 0 0 {_n(x3)} {_n(y3)} Z" fill="url(#{uid}-{tone})" '
            'stroke="#f3f3f3" stroke-opacity="0.55" stroke-width="0.8"/>')


def _label(i, n, label, tone):
    mid = SWEEP - (SWEEP / n) * (i + 0.5)
    x, y = _pt(R_LABEL, mid)
    lines = label_lines(label)
    size = (LABEL_SIZE_LONG if max(len(ln) for ln in lines) >= LABEL_LONG_AT
            else LABEL_SIZE)
    out = [f'<text x="{_n(x)}" y="{_n(y)}" '
           f'transform="rotate({_n(90 - mid)} {_n(x)} {_n(y)})" '
           f'text-anchor="middle" font-size="{size}" font-weight="700" '
           f'fill="{TONES[tone][3]}">']
    for k, line in enumerate(lines):
        dy = "0.35em" if len(lines) == 1 else ("-0.25em" if k == 0 else "1.05em")
        out.append(f'<tspan x="{_n(x)}" dy="{dy}">{_esc(line)}</tspan>')
    out.append("</text>")
    return "".join(out)


def _mark(uid, letter, frac):
    a = SWEEP - SWEEP * frac
    tip = _pt(R_OUT + 1, a)
    b1 = _pt(R_OUT + 13, a + 3.4)
    b2 = _pt(R_OUT + 13, a - 3.4)
    lx, ly = _pt(R_OUT + 21, a)
    return (f'<path d="M {_n(tip[0])} {_n(tip[1])} L {_n(b1[0])} {_n(b1[1])} '
            f'L {_n(b2[0])} {_n(b2[1])} Z" fill="#eef1f6" stroke="#0b0b0d" '
            f'stroke-width="0.8" filter="url(#{uid}-shadow)"/>'
            f'<text x="{_n(lx)}" y="{_n(ly)}" dy="0.35em" text-anchor="middle" '
            f'font-size="9" font-weight="700" fill="#eef1f6">'
            f'{_esc(letter)}</text>')


def _needle(uid, frac):
    a = SWEEP - SWEEP * frac
    tip = _pt(NEEDLE_LEN, a)
    b1 = _pt(NEEDLE_HALF, a + 90)
    b2 = _pt(NEEDLE_HALF, a - 90)
    tail = _pt(-NEEDLE_TAIL, a)
    return (f'<g filter="url(#{uid}-shadow)"><path d="M {_n(b1[0])} {_n(b1[1])} '
            f'L {_n(tip[0])} {_n(tip[1])} L {_n(b2[0])} {_n(b2[1])} '
            f'L {_n(tail[0])} {_n(tail[1])} Z" fill="url(#{uid}-needle)" '
            'stroke="#6a6e75" stroke-width="0.6"/></g>')


def gauge_svg(uid, segments, needle=None, marks=(), title=""):
    """One gauge.

    ``uid`` prefixes every gradient id, so several gauges share a page.
    ``segments`` is ``[(label, tone)]`` left to right, ``tone`` a ``TONES`` key.
    ``needle`` is a 0..1 position across the whole dial, or None for NO
    READING: the dial is then drawn dimmed with no needle, never with a needle
    parked at an end, which would read as the most extreme value there is.
    ``marks`` is ``[(letter, position)]`` rim markers; one with no position is
    left out.
    """
    segments = list(segments or [])
    n = max(1, len(segments))
    pos = fraction(needle)
    body = []
    # the housing and the bezel
    body.append(
        f'<path d="M {_n(CX - R_OUT - 9)} {_n(CY + 3)} A {_n(R_OUT + 9)} '
        f'{_n(R_OUT + 9)} 0 0 1 {_n(CX + R_OUT + 9)} {_n(CY + 3)} Z" '
        f'fill="#0b0b0d" filter="url(#{uid}-shadow)"/>')
    body.append(
        f'<path d="M {_n(CX - R_OUT - 6)} {_n(CY)} A {_n(R_OUT + 6)} '
        f'{_n(R_OUT + 6)} 0 0 1 {_n(CX + R_OUT + 6)} {_n(CY)}" fill="none" '
        f'stroke="url(#{uid}-bezel)" stroke-width="7"/>')
    dial = [_segment(uid, i, n, tone) for i, (_lab, tone) in enumerate(segments)]
    # the gloss over the upper band of the segments
    dial.append(
        f'<path d="M {_n(CX - R_OUT + 3)} {_n(CY)} A {_n(R_OUT - 3)} '
        f'{_n(R_OUT - 3)} 0 0 1 {_n(CX + R_OUT - 3)} {_n(CY)} '
        f'L {_n(CX + R_OUT - 16)} {_n(CY)} A {_n(R_OUT - 16)} {_n(R_OUT - 16)} '
        f'0 0 0 {_n(CX - R_OUT + 16)} {_n(CY)} Z" fill="url(#{uid}-gloss)"/>')
    dial += [_label(i, n, lab, tone) for i, (lab, tone) in enumerate(segments)]
    opacity = "1" if pos is not None else "0.35"
    body.append(f'<g opacity="{opacity}">{"".join(dial)}</g>')
    for letter, frac in marks or ():
        f = fraction(frac)
        if f is not None:
            body.append(_mark(uid, letter, f))
    # the dome, its ring, the base bar and its ticks
    body.append(
        f'<path d="M {_n(CX - R_IN)} {_n(CY)} A {_n(R_IN)} {_n(R_IN)} 0 0 1 '
        f'{_n(CX + R_IN)} {_n(CY)} Z" fill="url(#{uid}-dome)"/>')
    body.append(
        f'<path d="M {_n(CX - R_IN)} {_n(CY)} A {_n(R_IN)} {_n(R_IN)} 0 0 1 '
        f'{_n(CX + R_IN)} {_n(CY)}" fill="none" stroke="url(#{uid}-bezel)" '
        'stroke-width="3.5"/>')
    body.append(
        f'<rect x="{_n(CX - R_OUT - 10)}" y="{_n(CY)}" '
        f'width="{_n(2 * R_OUT + 20)}" height="7" rx="1.5" '
        f'fill="url(#{uid}-base)"/>')
    for k in range(11):
        x = CX - R_OUT + k * (2 * R_OUT / 10)
        body.append(f'<rect x="{_n(x - 0.6)}" y="{_n(CY + 9)}" width="1.2" '
                    f'height="{7 if k % 5 == 0 else 4}" fill="#c9ced6"/>')
    if pos is not None:
        body.append(_needle(uid, pos))
    body.append(
        f'<circle cx="{_n(CX)}" cy="{_n(CY)}" r="12.5" fill="#101114" '
        f'filter="url(#{uid}-shadow)"/>'
        f'<circle cx="{_n(CX)}" cy="{_n(CY)}" r="10.5" fill="url(#{uid}-hub)"/>'
        f'<circle cx="{_n(CX)}" cy="{_n(CY)}" r="6" fill="#17181b"/>'
        f'<circle cx="{_n(CX)}" cy="{_n(CY)}" r="4" fill="url(#{uid}-hub)"/>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {VIEW_W} '
            f'{VIEW_H}" width="100%" role="img">'
            f'<title>{_esc(title)}</title><defs>{_defs(uid)}</defs>'
            f'{"".join(body)}</svg>')
