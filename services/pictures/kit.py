"""The glossy drawing kit behind the generated pictures and the trade idea card.

Everything is Pillow on a 1200 x 630 layout grid, drawn at ``card_draw.SCALE``
(a 2400 x 1260 file): gradients, soft shadows, solid 3D sides, glass panels, SVG
path outlines and price candles. No browser and no SVG renderer, so a shape a
picture-maker wrote is only ever a list of points here - nothing in it can load a
file, open an address or run.

Two faces: Archivo (the headline face, ``fonts/``, SIL OFL 1.1) and Inter
(``card_draw.font``). A host without them falls back to Pillow's own.
"""
import functools
import logging
import math
import pathlib
import re

from shared import card_draw as D

log = logging.getLogger(__name__)

S = D.SCALE
W, H = D.WIDTH, D.HEIGHT
INK = (21, 29, 64)
WHITE = (255, 255, 255)
_ARCHIVO = pathlib.Path(__file__).parent / "fonts" / "archivo-latin.woff2"
_MONTSERRAT = D.REPO_ROOT / "deploy" / "site" / "assets" / "fonts" / "montserrat-800-latin.woff2"
_AA = 2                       # extra supersampling for outlines


def rgb(value):
    """``#rrggbb`` or a colour tuple as a tuple."""
    if isinstance(value, str):
        v = value.lstrip("#")
        return tuple(int(v[i:i + 2], 16) for i in (0, 2, 4))
    return tuple(value)


@functools.lru_cache(maxsize=256)
def face(size, weight=800, family="archivo", width=108):
    """A font at ``size`` layout px. ``weight`` is 100..900."""
    from PIL import ImageFont
    px = max(1, int(round(size * S)))
    if family == "narrow":                   # Archivo again, its condensed cut
        family, width = "archivo", 84
    path = {"archivo": _ARCHIVO, "inter": D._INTER, "montserrat": _MONTSERRAT}[family]
    try:
        f = ImageFont.truetype(str(path), px)
        try:
            f.set_variation_by_axes([weight, width] if family == "archivo" else [weight])
        except Exception:  # noqa: BLE001 -- one weight will do
            pass
        return f
    except Exception:  # noqa: BLE001 -- an ugly picture beats none
        log.debug("%s did not load", family, exc_info=True)
        return ImageFont.load_default(size=px)


# ── SVG path outlines ────────────────────────────────────────────────────────

_TOKEN = re.compile(r"([MmLlHhVvCcSsQqTtAaZz])|([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)")
_ARGS = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7, "Z": 0}
MAX_POINTS = 20000


def _arc(x0, y0, rx, ry, phi, large, sweep, x, y):
    """An SVG arc as points (the standard's own endpoint-to-centre conversion)."""
    rx, ry = abs(rx), abs(ry)
    if not rx or not ry or (x0 == x and y0 == y):
        return [(x, y)]
    p = math.radians(phi)
    c, s = math.cos(p), math.sin(p)
    dx, dy = (x0 - x) / 2, (y0 - y) / 2
    u, v = c * dx + s * dy, -s * dx + c * dy
    lam = (u / rx) ** 2 + (v / ry) ** 2
    if lam > 1:
        rx, ry = rx * math.sqrt(lam), ry * math.sqrt(lam)
    den = (rx * v) ** 2 + (ry * u) ** 2
    k = math.sqrt(max(0.0, ((rx * ry) ** 2 - den) / den)) if den else 0.0
    if bool(large) == bool(sweep):
        k = -k
    cu, cv = k * rx * v / ry, -k * ry * u / rx
    cx, cy = c * cu - s * cv + (x0 + x) / 2, s * cu + c * cv + (y0 + y) / 2
    a0 = math.atan2((v - cv) / ry, (u - cu) / rx)
    a1 = math.atan2((-v - cv) / ry, (-u - cu) / rx)
    if sweep and a1 < a0:
        a1 += 2 * math.pi
    if not sweep and a1 > a0:
        a1 -= 2 * math.pi
    n = max(4, int(abs(a1 - a0) / 0.12))
    out = []
    for i in range(1, n + 1):
        a = a0 + (a1 - a0) * i / n
        ex, ey = rx * math.cos(a), ry * math.sin(a)
        out.append((c * ex - s * ey + cx, s * ex + c * ey + cy))
    return out


def path(d):
    """An SVG path as ``[(points, closed), ...]``. Raises ValueError when it is
    not one, or is too long to be worth drawing."""
    toks = _TOKEN.findall(d or "")
    if re.sub(r"[\s,]+", "", _TOKEN.sub("", d or "")):
        raise ValueError("not an SVG path")
    out, cur = [], []
    x = y = sx = sy = 0.0
    prev, ctrl = "", (0.0, 0.0)
    i, cmd, total = 0, None, 0
    while i < len(toks):
        if toks[i][0]:
            cmd = toks[i][0]
            i += 1
        elif cmd is None or cmd in "Zz":
            raise ValueError("a number with no command")
        elif cmd == "M":
            cmd = "L"
        elif cmd == "m":
            cmd = "l"
        up, rel = cmd.upper(), cmd.islower()
        n = _ARGS[up]
        vals = [t[1] for t in toks[i:i + n]]
        if len(vals) < n or not all(vals):
            raise ValueError("a command is short of numbers")
        a = [float(v) for v in vals]
        if any(abs(v) > 5000 for v in a):
            raise ValueError("a point is far off the picture")
        i += n
        bx, by = (x, y) if rel else (0.0, 0.0)
        if up == "M":
            if len(cur) > 1:
                out.append((cur, False))
            x, y = bx + a[0], by + a[1]
            sx, sy, cur = x, y, [(x, y)]
        elif up == "Z":
            if cur:
                out.append((cur, True))
            x, y, cur = sx, sy, [(sx, sy)]
        else:
            if not cur:
                raise ValueError("a path starts with M")
            if up == "L":
                x, y = bx + a[0], by + a[1]
                cur.append((x, y))
            elif up == "H":
                x = bx + a[0]
                cur.append((x, y))
            elif up == "V":
                y = by + a[0]
                cur.append((x, y))
            elif up == "A":
                ex, ey = bx + a[5], by + a[6]
                cur += _arc(x, y, a[0], a[1], a[2], a[3], a[4], ex, ey)
                x, y = ex, ey
            else:
                pts = [(bx + a[k], by + a[k + 1]) for k in range(0, n, 2)]
                same = prev in (("C", "S") if up in "CS" else ("Q", "T"))
                refl = (2 * x - ctrl[0], 2 * y - ctrl[1]) if same else (x, y)
                if up in "ST":
                    pts = [refl] + pts
                p0, m = (x, y), 14
                for k in range(1, m + 1):
                    t, r = k / m, 1 - k / m
                    if up in "CS":
                        b = (r ** 3, 3 * r * r * t, 3 * r * t * t, t ** 3)
                    else:
                        b = (r * r, 2 * r * t, t * t)
                    q = [p0] + pts
                    cur.append((sum(w * p[0] for w, p in zip(b, q)),
                                sum(w * p[1] for w, p in zip(b, q))))
                ctrl, (x, y) = pts[-2], pts[-1]
        prev = up
        total += 1
        if total > 2000 or len(cur) > MAX_POINTS:
            raise ValueError("the path is too long")
    if len(cur) > 1:
        out.append((cur, False))
    if not out:
        raise ValueError("the path draws nothing")
    return out


def place(subs, x=0.0, y=0.0, k=1.0, turn=0.0, about=(0.0, 0.0)):
    """Subpaths scaled by ``k``, turned ``turn`` degrees about ``about`` (their own
    grid), then moved to ``x``, ``y``."""
    c, s = math.cos(math.radians(turn)), math.sin(math.radians(turn))
    ax, ay = about

    def at(p):
        u, v = p[0] - ax, p[1] - ay
        return (x + k * (ax + c * u - s * v), y + k * (ay + s * u + c * v))
    return [([at(p) for p in pts], closed) for pts, closed in subs]


def rect(x, y, w, h, r=0.0):
    """A rounded rectangle as one closed subpath."""
    r = max(0.0, min(r, w / 2, h / 2))
    if not r:
        return [([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], True)]
    pts = []
    for cx, cy, a in ((x + w - r, y + r, -90), (x + w - r, y + h - r, 0),
                      (x + r, y + h - r, 90), (x + r, y + r, 180)):
        for i in range(9):
            t = math.radians(a + i * 11.25)
            pts.append((cx + r * math.cos(t), cy + r * math.sin(t)))
    return [(pts, True)]


def circle(cx, cy, r):
    return rect(cx - r, cy - r, 2 * r, 2 * r, r)


class Scene:
    """One picture. Every call reads in layout px; ``drawn`` lists each text as
    ``(s, x0, y0, x1, y1)`` so a caller and a test can see where words landed."""

    def __init__(self, ground=(6, 11, 24), glow=None, centre=(0.5, 0.4)):
        from PIL import Image
        self.im = Image.new("RGB", (W * S, H * S), ground)
        self.drawn = []
        self.cut = []             # words that did not fit and lost their end
        if glow:
            self.halo(centre[0] * W, centre[1] * H, W * 0.62, H * 0.95, glow, 1.0)

    # ── masks ────────────────────────────────────────────────────────────────
    def _mask(self, subs, stroke=0.0, grow=0.0):
        """``(mask, (x, y))``: an anti-aliased mask in file px and where it goes."""
        from PIL import Image, ImageDraw
        pad = stroke / 2 + grow + 1
        xs = [p[0] for pts, _ in subs for p in pts]
        ys = [p[1] for pts, _ in subs for p in pts]
        x0 = max(-W, math.floor(min(xs) - pad))
        y0 = max(-H, math.floor(min(ys) - pad))
        x1 = min(2 * W, math.ceil(max(xs) + pad))
        y1 = min(2 * H, math.ceil(max(ys) + pad))
        k = S * _AA
        m = Image.new("L", (max(1, (x1 - x0) * k), max(1, (y1 - y0) * k)), 0)
        d = ImageDraw.Draw(m)
        for pts, closed in subs:
            q = [((x - x0) * k, (y - y0) * k) for x, y in pts]
            if stroke:
                if closed:
                    q = q + q[:2]
                w = max(1, int(round(stroke * k)))
                d.line(q, fill=255, width=w, joint="curve")
                for px, py in (q[0], q[-1]):
                    d.ellipse((px - w / 2, py - w / 2, px + w / 2, py + w / 2), fill=255)
            elif len(q) > 2:
                d.polygon(q, fill=255)
        m = m.resize((max(1, (x1 - x0) * S), max(1, (y1 - y0) * S)), Image.Resampling.BOX)
        return m, (int(x0 * S), int(y0 * S))

    def _lay(self, paint, mask, at, alpha=1.0):
        if alpha < 1:
            mask = mask.point(lambda v: int(v * alpha))
        self.im.paste(paint, at, mask)

    def _paint(self, fill, size):
        """A solid colour, or a two-colour gradient ``(a, b, "v" | "d")``."""
        from PIL import Image
        if len(fill) == 3 and isinstance(fill[2], str):
            a, b, way = rgb(fill[0]), rgb(fill[1]), fill[2]
            ramp = Image.linear_gradient("L")
            if way == "d":
                ramp = Image.blend(ramp, ramp.transpose(Image.Transpose.ROTATE_90)
                                   .transpose(Image.Transpose.FLIP_LEFT_RIGHT), 0.5)
            ramp = ramp.resize(size, Image.Resampling.BILINEAR)
            return Image.composite(Image.new("RGB", size, b), Image.new("RGB", size, a), ramp)
        return Image.new("RGB", size, rgb(fill))

    def shadow(self, mask, at, dx, dy, blur, colour=(0, 0, 0), alpha=0.45):
        from PIL import Image, ImageFilter
        p = int(blur * S * 2.5) + 2
        big = Image.new("L", (mask.width + 2 * p, mask.height + 2 * p), 0)
        big.paste(mask, (p, p))
        if blur:
            big = big.filter(ImageFilter.GaussianBlur(blur * S))
        self._lay(Image.new("RGB", big.size, rgb(colour)), big,
                  (at[0] - p + int(dx * S), at[1] - p + int(dy * S)), alpha)

    # ── shapes ───────────────────────────────────────────────────────────────
    def fill(self, subs, paint, *, drop=False, alpha=1.0):
        m, at = self._mask(subs)
        if drop:
            self.shadow(m, at, 3, 9, 8)
        self._lay(self._paint(paint, m.size), m, at, alpha)

    def stroke(self, subs, width, paint, *, alpha=1.0, glow=None):
        m, at = self._mask(subs, stroke=width)
        if glow:
            self.shadow(m, at, 0, 0, 5, glow, 0.9)
        self._lay(self._paint(paint, m.size), m, at, alpha)

    def line(self, pts, width, paint, **kw):
        self.stroke([(list(pts), False)], width, paint, **kw)

    def solid(self, subs, paint, side, depth=7, *, drop=True, edge=None, edge_width=3):
        """A shape with a solid 3D side: ``side`` coloured, ``depth`` px deep."""
        m, at = self._mask(subs)
        if drop:
            self.shadow(m, at, depth * 0.6 + 2, depth + 7, 8)
        dark = self._paint(side, m.size)
        for i in range(depth * S, 0, -1):
            self.im.paste(dark, (at[0] + int(i * 0.8), at[1] + i), m)
        self._lay(self._paint(paint, m.size), m, at)
        if edge:
            self.stroke(subs, edge_width, edge)

    def halo(self, cx, cy, rx, ry, colour, alpha):
        """A soft oval of light."""
        from PIL import Image, ImageOps
        size = (int(2 * rx * S), int(2 * ry * S))
        m = ImageOps.invert(Image.radial_gradient("L")).resize(size, Image.Resampling.BILINEAR)
        # radial_gradient reaches 255 at the corners; fade to nothing at the edge.
        m = m.point(lambda v: max(0, int((v - 75) * 255 / 180)))
        self._lay(Image.new("RGB", size, rgb(colour)), m,
                  (int((cx - rx) * S), int((cy - ry) * S)), alpha)

    def clip(self, subs, draw):
        """Run ``draw(self)`` and keep what it drew only inside ``subs``."""
        before = self.im.copy()
        draw(self)
        after, self.im = self.im, before
        m, at = self._mask(subs)
        self.im.paste(after.crop((at[0], at[1], at[0] + m.width, at[1] + m.height)), at, m)

    def layer(self, draw, blur=0.0, alpha=1.0):
        """Run ``draw(self)``, then blend what it changed back in, blurred."""
        from PIL import Image, ImageFilter
        before = self.im.copy()
        draw(self)
        after = self.im.filter(ImageFilter.GaussianBlur(blur * S)) if blur else self.im
        self.im = Image.blend(before, after, alpha)

    # ── words ────────────────────────────────────────────────────────────────
    @staticmethod
    def width(s, size, weight=800, family="archivo", ls=0.0):
        return face(size, weight, family).getlength(s) / S + ls * size * max(0, len(s) - 1)

    def text(self, x, y, s, size, paint=INK, weight=800, *, family="archivo", align="left",
             w=0.0, ls=0.0, turn=0.0, effects=()):
        """One line whose capitals' middle sits near ``y + size / 2``. ``effects`` are
        ``(dx, dy, blur, colour, alpha)``, drawn first to last under the words."""
        from PIL import Image, ImageDraw
        s = str(s)
        if not s:
            return 0.0
        f = face(size, weight, family)
        tw = self.width(s, size, weight, family, ls)
        x = x + (w - tw) / 2 if align == "center" else x + w - tw if align == "right" else x
        pad = 6
        mask = Image.new("L", (int((tw + 2 * pad) * S) + 2, int(size * 1.5 * S)), 0)
        d = ImageDraw.Draw(mask)
        base = size * 1.06
        if ls:
            cx = pad * S
            for ch in s:
                d.text((cx, base * S), ch, font=f, fill=255, anchor="ls")
                cx += f.getlength(ch) + ls * size * S
        else:
            d.text((pad * S, base * S), s, font=f, fill=255, anchor="ls")
        at = [int((x - pad) * S), int((y - size * 0.2) * S)]
        if turn:
            old = mask.size
            mask = mask.rotate(-turn, Image.Resampling.BICUBIC, expand=True)
            at = [at[0] - (mask.width - old[0]) // 2, at[1] - (mask.height - old[1]) // 2]
        for dx, dy, blur, colour, alpha in effects:
            self.shadow(mask, at, dx, dy, blur, colour, alpha)
        self._lay(self._paint(paint, mask.size), mask, tuple(at))
        self.drawn.append((s, x, y, x + tw, y + size))
        return tw

    def rows(self, s, size, weight, w, family="archivo", ls=0.0, most=9, split=False):
        """``s`` as balanced lines no wider than ``w``, or None when it does not
        fit in ``most`` of them."""
        # A name with a number stays on one line; "Nasdaq-100" may break after its dash.
        words = [q.replace("\u00a0", " ") for q in
                 re.sub(r"(S&P|Russell|Dow) (\d)", "\\1\u00a0\\2", str(s)).split(" ") if q]
        if split:
            words = [q for word in words for q in re.sub(r"(\w-|&P )(?=\w)", "\\1\n", word).split("\n")]

        def pack(limit):
            out = [""]
            for word in words:
                gap = "" if not out[-1] or (split and out[-1][-1] in "- ") else " "
                if out[-1] and self.width(out[-1] + gap + word, size, weight, family, ls) > limit:
                    out.append(word)
                else:
                    out[-1] += gap + word
            return [r.strip() for r in out if r]
        if not words or max(self.width(q, size, weight, family, ls) for q in words) > w:
            return None if words else []
        best = pack(w)
        if len(best) > most:
            return None
        lo, hi = w * 0.4, w              # narrow the column while the count holds
        for _ in range(7):
            mid = (lo + hi) / 2
            t = pack(mid)
            if len(t) <= len(best) and max(self.width(r, size, weight, family, ls) for r in t) <= mid:
                hi, best = mid, t
            else:
                lo = mid
        return best

    def fit(self, s, sizes, weight, w, h, *, lh=1.0, most=9, family="archivo", ls=0.0,
            split=False):
        """``(size, lines)``: the largest of ``sizes`` at which ``s`` fits ``w`` x
        ``h``, or the smallest with its words cut to fit."""
        for size in sizes:
            lines = self.rows(s, size, weight, w, family, ls, most, split)
            if lines is not None and len(lines) * size * lh <= h + 1:
                return size, lines
        size, words = sizes[-1], str(s).split()
        self.cut.append(str(s))
        while words:
            words.pop()
            lines = self.rows(" ".join(words) + "…", size, weight, w, family, ls, most)
            if lines and len(lines) * size * lh <= h + 1:
                return size, lines
        return size, []

    def block(self, x, y, w, lines, size, paint=INK, weight=800, *, lh=1.05, align="center", **kw):
        """Several lines; returns the y below them."""
        for ln in lines:
            self.text(x, y, ln, size, paint, weight, align=align, w=w, **kw)
            y += size * lh
        return y

    # ── price ────────────────────────────────────────────────────────────────
    def candles(self, bars, x0, x1, y0, y1, *, wick=1.4):
        """``[open, high, low, close]`` rows as candles filling the box."""
        if len(bars) < 2:
            return
        lo, hi = min(b[2] for b in bars), max(b[1] for b in bars)
        span = (hi - lo) or 1.0
        step = (x1 - x0) / len(bars)
        bw = max(1.5, step * 0.62)
        for i, (o, h, l, c) in enumerate(bars):
            x = x0 + step * (i + 0.5)
            a, b, t, z = (y1 - (v - lo) / span * (y1 - y0) for v in (max(o, c), min(o, c), h, l))
            up = c >= o
            self.im.paste(rgb("#7dffb8" if up else "#ff8a80"),
                          (int((x - wick / 2) * S), int(t * S), int((x + wick / 2) * S), max(int(t * S) + 1, int(z * S))))
            self.im.paste(rgb("#25d07a" if up else "#f0443a"),
                          (int((x - bw / 2) * S), int(a * S), max(int((x - bw / 2) * S) + 1, int((x + bw / 2) * S)),
                           max(int(a * S) + 3, int(b * S))))

    def lockup(self, cx, y, colour, *, size=21):
        """The mark and NEURALSTRIKE, centred on ``cx``."""
        tw = self.width("NEURALSTRIKE", size, 800, "montserrat", 0.14)
        x, m, k = cx - (tw + 42) / 2, 32, 0.5
        top = y - 4
        self.line([(x + 6 * k, top + 32 * k), (x + 58 * k, top + 32 * k)], 1.8, colour)
        self.line([(x + 20 * k, top + 11 * k), (x + 32 * k, top + 23 * k), (x + 44 * k, top + 11 * k)], 2.5, colour)
        self.line([(x + 20 * k, top + 53 * k), (x + 32 * k, top + 41 * k), (x + 44 * k, top + 53 * k)], 3.2, colour)
        self.text(x + m + 10, y, "NEURALSTRIKE", size, colour, 800, family="montserrat", ls=0.14)

    def png(self):
        return D.png_bytes(self.im)
