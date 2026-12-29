"""Draw a market report's picture: two glass roads, one solid object, tilted panes.

The layout is the operator's own (a brief and a picture to match, 2026-12-29) and
is the same for every report, so the reports read as one series. The two roads are
the S&P 500 and the Nasdaq-100: they leave from one height, and each one's far end
is as high or as low as its move, to one scale. The object is what the story turns
on. Takes ``report_plan.check``'s plan; every figure in it was read off the report
by code.
"""
import math

import numpy as np

from services.pictures import kit, objects
from services.pictures.space import Camera, Sprite, Stage, turn

ICE, AMBER, RED, GREEN = "#8fc6f2", "#ffb84d", "#ff5548", "#4fdc8c"
PALE, DIM, WHITE = "#cfdcea", "#9fb3c8", "#ffffff"
MIN = 12.5                                   # the smallest words on the picture, layout px
_DARK = ((0, 1.2, 1.6, (0, 0, 0), 0.6),)
LEVEL, REACH, APART = 400, 112, 104          # the roads: where they leave, how far an end may go, the least gap
HIGH, LOW = 322, 478                         # where the roads' ends may be: there is a price tag past each
CX = 420                                     # the object's middle


def tone(change, name=""):
    """The colour of a move. Fear rising is not good news, so the VIX is amber or blue."""
    v = str(change).strip()[:1]
    if "vix" in name.lower():
        return AMBER if v == "+" else ICE
    return RED if v and v in "−-" else GREEN if v == "+" else PALE


def ends(a, b):
    """``(start, end of a, end of b)`` (y, layout px) for two moves in percent. The
    larger move goes ``REACH``; when the two would touch, the one behind drops
    back, so the order is always the real one."""
    k = REACH / max(abs(a), abs(b), 1e-9)
    ya, yb = -a * k, -b * k
    if abs(ya - yb) < APART:
        mid, lead = (ya + yb) / 2, (1 if a >= b else -1) * APART / 2
        ya, yb = mid - lead, mid + lead
    if abs(ya - yb) > LOW - HIGH:            # one up and one down, both far
        k = (LOW - HIGH) / abs(ya - yb)
        ya, yb = ya * k, yb * k
    start = min(max(LEVEL, HIGH - min(ya, yb)), LOW - max(ya, yb))
    return start, start + ya, start + yb


def _line(s, x, y, w, words, top, paint=WHITE, weight=700, align="left", low=MIN, family="narrow", **kw):
    """One line at the largest size up to ``top`` that fits; cut words are noted."""
    size, ls = top, kw.get("ls", 0)
    while size > low and s.width(words, size, weight, family, ls) > w:
        size -= 0.5
    if s.width(words, size, weight, family, ls) > w + 1:
        s.cut.append(words)
        got = s.fit(words, [size], weight, w, size * 1.2, most=1, family=family)[1]
        s.cut.pop()
        words = got[0] if got else ""
    kw.setdefault("effects", _DARK)
    s.text(x, y, words, size, paint, weight, align=align, w=w, family=family, **kw)
    return size


def _fit(s, words, top, weight, w, h, most, lh, low=MIN):
    sizes = [top - i * 0.5 for i in range(int((top - low) * 2) + 1)]
    return s.fit(words, sizes, weight, w, h, lh=lh, most=most, family="narrow")


def _block(s, x, y, w, h, words, top, paint=WHITE, weight=700, most=3, lh=1.12, align="left", low=MIN):
    size, lines = _fit(s, words, top, weight, w, h, most, lh, low)
    return s.block(x, y, w, lines, size, paint, weight, lh=lh, align=align, family="narrow", effects=_DARK)


def _move(s, x, y, w, change, size, name="", align="left", low=MIN, paint=None):
    """The mark and the change together, the mark drawn: the face has none."""
    paint = paint or tone(change, name)
    while size > low and size * 0.92 + s.width(change, size, 800, "narrow") > w:
        size -= 0.5
    whole = size * 0.92 + s.width(change, size, 800, "narrow")
    x = x + (w - whole) / 2 if align == "center" else x + w - whole if align == "right" else x
    k, top, v = size * 0.68, y + size * 0.15, str(change)[:1]
    if v == "+":
        s.fill([([(x, top + k), (x + k / 2, top), (x + k, top + k)], True)], paint)
    elif v and v in "−-":
        s.fill([([(x, top), (x + k / 2, top + k), (x + k, top)], True)], paint)
    s.text(x + size * 0.92, y, change, size, paint, 800, family="narrow", effects=_DARK)
    return whole


class _Picture:
    def __init__(self, plan):
        self.p, self.s = plan, Stage()
        a, b = plan["a"]["number"], plan["b"]["number"]
        y, ya, yb = ends(a, b)
        self.a = self._road(y, (250, y + 34), (1010, ya), 0.0)
        self.b = self._road(y, (196, y - 96), (1050, yb), 0.9)

    @staticmethod
    def _road(level, start, end, phase):
        """A road's middle: through the common height, then to its own end."""
        (x0, y0), (x1, y1) = start, end
        out = []
        for i in range(121):
            u = i / 120
            rise = 1 / (1 + math.exp(-11 * (u - 0.62)))
            lead = (y0 - level) * max(0.0, 1 - u / 0.40) ** 1.5
            out.append((x0 + (x1 - x0) * u, level + lead + (y1 - level) * rise
                        + 8 * math.sin(u * 8.5 + phase) * (1 - u) ** 0.5))
        return np.array(out)

    # ── the room ─────────────────────────────────────────────────────────────
    def room(self):
        s = self.s
        s.ground("#0a1420", "#0b1826")
        s.halo(600, 250, 760, 420, "#1c3a58", 0.85)
        s.halo(300, 380, 420, 260, "#3a1c26", 0.40)
        s.halo(820, 420, 420, 240, "#16384f", 0.55)
        cam = Camera(cy=240, zoom=720, tilt=24, height=2.4)
        s.floor(cam, "#4c86b8", alpha=0.42)
        for i in range(46):                  # faint streams of data; the same every time
            x = (i * 197.3) % 360 + (0 if i % 2 else 840)
            y = 150 + (i * 83.7) % 210
            for j in range(4 + i % 6):
                s.fill(kit.rect(x, y + j * 5, 2 + (i * j) % 4, 2), "#7fb4de", alpha=0.10 + (i % 4) * 0.05)
        for i in range(22):
            x, y, r = (i * 311.7) % 1200, 150 + (i * 127.1) % 440, 0.9 + (i % 4) * 0.6
            m, at = s._mask(kit.circle(x, y, r))
            s.glow(m, at, 1.5 + i % 3, "#7cc4ff", 0.7)

    # ── the roads and what they say ──────────────────────────────────────────
    def roads(self):
        for key, line in (("b", self.b), ("a", self.a)):
            t = self.p[key]
            lead = key == "a"
            colour = ICE if lead else tone(t["change"])
            face = ("#9cc8ea", "#33607f", "v") if lead else (
                ("#ff7a63", "#8d1f22", "v") if t["number"] < 0 else ("#7be8ad", "#17683f", "v"))
            wide = np.interp(np.linspace(0, 1, len(line)), [0, 0.5, 1], [24, 34, 46])
            self.s.track(line, wide, face, colour, alpha=0.62 if lead else 0.80, power=0.45 if lead else 0.95)

    def flags(self):
        """The two index figures, each on a pane that points at its own road: the
        higher road's above it, the lower one's below."""
        up_first = self.a[-1][1] < self.b[-1][1]
        for key, line, above in (("a", self.a, up_first), ("b", self.b, not up_first)):
            t, w = self.p[key], 212
            h, x = (82 if t.get("note") else 62), (722 if above else 790)

            def y_at(px, line=line):
                return float(np.interp(px, line[:, 0], line[:, 1]))
            tilt = max(-6.0, min(6.0, math.degrees(math.atan2(y_at(x + w) - y_at(x), w)) * 0.4))
            spots = (x + 34, x + w - 36)
            if above:
                top = max(201, min(y_at(px) for px in spots) - 42 - h)
                legs = [((px - 9, top + h - 5), (px, y_at(px) - 12), (px + 9, top + h - 5)) for px in spots]
            else:
                top = min(626 - h, max(y_at(px) for px in spots) + 48)
                legs = [((px - 9, top + 6), (px, y_at(px) + 14), (px + 9, top + 6)) for px in spots]

            def draw(g, t=t):
                _line(g, 13, 8, w - 26, t["name"].upper() + ":", 16.5, PALE, 700)
                n = _line(g, 13, 29, w * 0.52, t["value"], 24, WHITE, 800)
                wide = g.width(t["value"], n, 800, "narrow")
                _move(g, 13 + wide + 10, 31, w - 36 - wide, t["change"], 20.5)
                if t.get("note"):
                    _line(g, 13, 58, w - 26, t["note"], 15, ICE if key == "a" else "#ffc2b8" if t["number"] < 0
                          else "#c4f5d8", 700)
            self.s.glass(w, h, draw, turn((x, top, w, h), roll=tilt, yaw=-6), r=8, legs=legs)

    # ── the object ───────────────────────────────────────────────────────────
    def hero(self):
        f = self.p["focus"]
        (self._chip if f["object"] == "chip" else self._object)(f)
        self._label(f)

    def _label(self, f):
        """The object's own figures under it: the price, the move and since when."""
        s, size = self.s, 21
        dark = ((0, 0, 5, (0, 0, 0), 1), (0, 1, 2, (0, 0, 0), 1))
        paint, price = tone(f["change"], f["name"]), f["value"]
        first = s.width(price, size, 800, "narrow") + 10 if price else 0
        whole = first + size * 0.92 + s.width(f["change"], size, 800, "narrow")
        x, y = CX - whole / 2, 405
        s.fill(kit.rect(x - 11, y - 5, whole + 22, 31, 8), "#0c1624", alpha=0.80)
        s.stroke(kit.rect(x - 11, y - 5, whole + 22, 31, 8), 1, paint, alpha=0.7)
        if price:
            _line(s, x, y, first, price, size, WHITE, 800)
        _move(s, x + first, y, whole - first + 1, f["change"], size, f["name"], paint=paint)
        under = [] if f["object"] == "chip" else [f["name"]]
        under += [f["note"]] if f.get("note") else []
        if under:
            _line(s, CX - 100, 433, 200, ", ".join(under), 15, WHITE, 700, "center", effects=dark)

    def _wires(self, colour, cx=CX, cy=316):
        """Tracks running out from under the object over the floor."""
        s = self.s
        for i in range(15):
            a = math.radians(150 + i * 17 if i < 8 else -58 + (i - 8) * 17)
            x0, y0 = cx + 70 * math.cos(a), cy + 34 * math.sin(a)
            r = 118 + (i * 37) % 60
            x1, y1 = cx + r * math.cos(a), cy + r * 0.52 * math.sin(a)
            x2 = x1 + (22 if math.cos(a) > 0 else -22)
            tint = colour if i % 3 else ICE
            s.line([(x0, y0), (x1, y1), (x2, y1)], 1.2, tint, alpha=0.55)
            m, at = s._mask(kit.circle(x2, y1, 2.2))
            s.glow(m, at, 3, tint, 0.9)

    def _board(self, n, words, colour, small=False):
        """A flat chip: ``(legs, body)`` sprites of ``n`` px."""
        k = n / 300
        legs, body = Sprite(n, n), Sprite(n, n)
        for i in range(11 if not small else 7):
            q = (44 + i * (212 / (10 if not small else 6))) * k
            t = (9 if not small else 15) * k
            for box in ((q - t / 2, 2, t, 34 * k), (q - t / 2, n - 2 - 34 * k, t, 34 * k),
                        (2, q - t / 2, 34 * k, t), (n - 2 - 34 * k, q - t / 2, 34 * k, t)):
                legs.fill(kit.rect(*box, 2 * k), ("#f2f6fb", "#6d7c8e", "d"))
        body.fill(kit.rect(28 * k, 28 * k, 244 * k, 244 * k, 12 * k), ("#35465a", "#101a27", "d"))
        body.stroke(kit.rect(29 * k, 29 * k, 242 * k, 242 * k, 11 * k), 2 * k, "#a9c2da", alpha=0.75)
        if not small:
            for i in range(9):
                q = (52 + i * 24.5) * k
                body.line([(q, 32 * k), (q, 50 * k)], 2.2 * k, colour, alpha=0.85)
                body.line([(q, 268 * k), (q, 250 * k)], 2.2 * k, colour, alpha=0.85)
                body.line([(32 * k, q), (50 * k, q)], 2.2 * k, colour, alpha=0.85)
                body.line([(268 * k, q), (250 * k, q)], 2.2 * k, colour, alpha=0.85)
        words(body, k)
        return legs, body

    def _chip(self, f):
        s, colour = self.s, tone(f["change"], f["name"])
        self._wires(colour)
        name, _, tick = f["name"].partition(" (")
        tick = tick.rstrip(")")
        n = 300
        legs, body = self._board(n, lambda g, k: None, colour)
        flat = dict(yaw=0, pitch=47, roll=-17, far=900)
        area = (CX - 102, 220, 206, 206)
        base = turn(area, **flat)
        # Light spilling out from under it.
        for r, power in ((112, 0.55), (74, 0.8)):
            m, at = s._mask([([(CX + r * math.cos(t / 20 * math.pi), 330 + r * 0.5 * math.sin(t / 20 * math.pi))
                               for t in range(40)], True)])
            s.glow(m, at, 17, colour, power)
        s.slab(legs, [(x, y + 9) for x, y in base], (0, 3), ("#7d8b9b", "#2a3644"), shadow=0.7)
        s.slab(body, base, (0, 12), ("#566c84", "#0a111b"), shadow=0)
        # The die: a smaller block standing on the board, with the name cut in.
        lid = Sprite(n, n)
        lid.fill(kit.rect(4, 4, n - 8, n - 8, 20), ("#8ea6bf", "#25364a", "d"))
        lid.clip(kit.rect(4, 4, n - 8, n - 8, 20), lambda c: (c.halo(70, 40, 260, 170, "#e6f3ff", 0.55),
                                                              c.halo(280, 290, 200, 130, colour, 0.35)))
        lid.stroke(kit.rect(5, 5, n - 10, n - 10, 19), 3, "#e2eefa", alpha=0.85)
        big = tick or name.upper()
        _line(lid, 22, 66, n - 44, big, 104, WHITE, 900, "center", effects=((0, 4, 5, (0, 0, 0), 0.55),))
        if tick:
            _line(lid, 22, 178, n - 44, name.upper(), 42, WHITE, 700, "center", effects=((0, 2, 4, (0, 0, 0), 0.6),))
        x, y, w, h = area
        top = [(px, py - 15) for px, py in turn((x + w * 0.205, y + h * 0.205, w * 0.59, h * 0.59), **flat)]
        s.slab(lid, top, (0, 13), ("#6d859e", "#111c29"), shadow=0.5)
        s.drawn += [(t, *s._where(top, n, n, *box)) for t, *box in lid.drawn]
        s.cut += lid.cut

    def _object(self, f):
        s, colour = self.s, tone(f["change"], f["name"])
        self._wires(colour, cy=350)
        m, at = s._mask([([(CX + 96 * math.cos(t / 20 * math.pi), 372 + 32 * math.sin(t / 20 * math.pi))
                           for t in range(40)], True)])
        s.glow(m, at, 15, colour, 0.8)
        art = Sprite(330, 330)
        objects.READY[f["object"]](art, 5, 5)
        s.slab(art, turn((CX - 84, 212, 176, 176), yaw=-24, pitch=6, roll=-3), (10, 5), ("#6d859e", "#0c1420"))

    def movers(self):
        """The stocks beside the object: small chips when they are chip stocks, plain
        panes when they are not, under a line that says since when."""
        s, rows = self.s, self.p["movers"]
        if not rows:
            return
        _line(s, 526, 203, 182, self.p["movers_note"], 14.5, PALE, 700, "center", low=12,
              effects=((0, 0, 4, (0, 0, 0), 1),))
        if self.p["as_chips"]:
            spots = ((566, 256), (656, 272), (594, 326)) if len(rows) > 2 else ((570, 262), (640, 316))
            for (cx, cy), m in zip(spots, rows):
                self._small_chip(cx, cy, m)
            return
        for i, m in enumerate(rows):
            w, h = 88, 58
            x, y = 527 + (i % 2) * 95 + (i // 2) * 5, 223 + (i // 2) * 66

            def pane(g, m=m):
                if m["ticker"]:
                    _line(g, 5, 8, w - 10, m["ticker"], 19, WHITE, 800, "center")
                else:
                    _block(g, 5, 6, w - 10, 27, m["name"].replace("-computing", " computing"), 14, WHITE, 700, 2,
                           0.98, "center", 10.5)
                _move(g, 5, 34, w - 10, m["change"], 16.5, align="center")
            s.glass(w, h, pane, turn((x, y, w, h), yaw=7, roll=-3), r=8, depth=(2, 4), power=0.3, density=0.82)

    def _small_chip(self, cx, cy, m):
        s, paint = self.s, tone(m["change"])

        def words(g, k):
            _line(g, 40 * k, 74 * k, 220 * k, m["ticker"], 74 * k, WHITE, 800, "center", low=20 * k)
            _line(g, 38 * k, 162 * k, 224 * k, m["change"], 64 * k, paint, 800, "center", low=20 * k)
        n = 260
        legs, body = self._board(n, words, paint, small=True)
        quad = turn((cx - 44, cy - 44, 88, 88), pitch=43, roll=-12, far=900)
        s.slab(legs, [(x, y + 4) for x, y in quad], (0, 2), ("#7d8b9b", "#2a3644"), shadow=0.6)
        s.slab(body, quad, (0, 7), ("#506478", "#0a111b"), shadow=0)
        s.drawn += [(t, *s._where(quad, n, n, *box)) for t, *box in body.drawn]
        s.cut += body.cut

    # ── the head ─────────────────────────────────────────────────────────────
    def head(self):
        s, p = self.s, self.p
        s.halo(600, 40, 330, 64, "#2d6a9c", 0.42)
        s.text(300, 14, "NEURALSTRIKE", 44, ("#ffffff", "#9cc2e4", "v"), 800, family="montserrat", ls=0.05,
               align="center", w=600, effects=((0, 0, 14, "#58b4f5", 0.65), (0, 7, 6, (0, 0, 0), 0.7),
                                               *[(0.3 * i, i, 0, "#25435f" if i > 2 else "#5d8db5", 1)
                                                 for i in range(4, 0, -1)]))
        size = 16
        w = s.width(p["stamp"], size, 600, "narrow", 0.03) + 34

        def pill(g):
            _line(g, 10, 5.5, w - 20, p["stamp"], size, "#e3eef9", 600, "center", ls=0.03)
        s.glass(w, 28, pill, turn((600 - w / 2, 67, w, 28)), r=7, depth=(0, 2), power=0.3)
        sub, big = p.get("subtitle"), p["headline"].upper()
        w, h = 796, 92

        def banner(g):
            room = 48 if sub else 76
            fit = _fit(g, big, 44, 800, w - 40, room, 1 if sub else 2, 1.0, 26 if sub else 20)
            size, lines = fit
            tall = len(lines) * size
            y = (h - tall - (27 if sub else 0)) / 2 - 1
            g.block(20, y, w - 40, lines, size, WHITE, 800, lh=1.0, family="narrow",
                    effects=((0, 2.5, 3, (0, 0, 0), 0.55),))
            if sub:
                _line(g, 20, y + tall + 8, w - 40, sub, 21, "#c3d6e8", 500, "center")
        quad = turn((600 - w / 2, 104, w, h))
        s.glass(w, h, banner, quad, r=11, density=0.76, power=0.5)
        for y in (105, 196):                 # a light along the top and the bottom edge
            m, at = s._mask([([(420, y), (780, y)], False)], stroke=1.6)
            s.glow(m, at, 5, "#7cc8ff", 1.0)

    # ── the panes ────────────────────────────────────────────────────────────
    def call(self):
        t = self.p["thesis"]
        w, h = 262, 134

        def draw(g):
            _line(g, 15, 12, 130, t["title"] + ":", 16.5, PALE, 700)
            _block(g, 15, 36, 134, 88, t["text"].upper(), 25, WHITE, 800, 5, 1.08)
            self._dial(g, 204, 68, 41, t["dial"], t["dial_word"])
        self.s.glass(w, h, draw, turn((40, 214, w, h), yaw=16, roll=-3.5))

    @staticmethod
    def _dial(g, cx, cy, r, value, word):
        """A ring filled to ``value``'s part of 100, with its words inside."""
        shown, part = value
        g.stroke(kit.circle(cx, cy, r), 8, "#0f1a28")
        g.stroke(kit.circle(cx, cy, r + 4.5), 0.8, "#a9c2da", alpha=0.4)

        def arc(a, b, rad):
            n = max(2, int(abs(b - a) / 4))
            return [(cx + rad * math.sin(math.radians(a + (b - a) * i / n)),
                     cy - rad * math.cos(math.radians(a + (b - a) * i / n))) for i in range(n + 1)]
        g.line(arc(0, 360 * part / 100, r), 8, ("#7ef0c0", "#5f86ff", "v"), glow="#4fb6e8")
        g.line(arc(0, 360 * part / 100, r + 2), 1.4, WHITE, alpha=0.5)
        _line(g, cx - r + 7, cy - 17, 2 * r - 14, shown, 27, "#8fe3f5", 800, "center")
        _line(g, cx - r + 9, cy + 11, 2 * r - 18, word, 12, PALE, 600, "center", low=9.5)

    def mood(self):
        d = self.p["mood"]
        m = d.get("sentiment")
        if not m:
            return
        w, h = 240, 208
        side = " · ".join(p for p in (f"Regime: {d['regime']['word']}" if d.get("regime") else "",
                                      f"Momentum: {d['momentum']}" if d.get("momentum") else "") if p)

        def draw(g):
            _line(g, 15, 12, w - 30, "SENTIMENT:", 16.5, PALE, 700)
            size = _line(g, 15, 34, 100, f"{m['shown']} / 10", 21, WHITE, 800)
            x = 15 + g.width(f"{m['shown']} / 10", size, 800, "narrow") + 8
            _line(g, x, 35, w - 14 - x, "· " + m["word"].upper(), 19, self._mood(m["value"]), 800)
            self._gauge(g, w / 2, 154, 78, m["value"] / 10)
            low = [f"Five-day average {m['average']}"] if m["average"] else []
            _line(g, 12, 169, w - 24, low[0], 13.5, PALE, 600, "center") if low else None
            _line(g, 10, 186, w - 20, side, 12.5, DIM, 600, "center", low=10) if side else None
        self.s.glass(w, h, draw, turn((66, 372, w, h), yaw=16, roll=-3.5))

    @staticmethod
    def _mood(v):
        return RED if v < 4 else "#ff8a5c" if v < 5 else "#ffd479" if v < 6.5 else GREEN

    @staticmethod
    def _gauge(g, cx, cy, r, part):
        def at(t, rad):
            a = math.pi * (1 - t)
            return cx + rad * math.cos(a), cy - rad * math.sin(a)

        def band(t0, t1, r0, r1):
            n = 10
            return [([at(t0 + (t1 - t0) * i / n, r1) for i in range(n + 1)]
                     + [at(t1 - (t1 - t0) * i / n, r0) for i in range(n + 1)], True)]
        colours = ("#f0443a", "#f5733f", "#f2ab4a", "#a9cf62", "#46c98c")
        for i, c in enumerate(colours):
            t0, t1 = i / 5 + 0.007, (i + 1) / 5 - 0.007
            m, spot = g._mask(band(t0, t1, r - 20, r))
            g.shadow(m, spot, 0, 0, 5, c, 0.40)
            g.fill([([(x + 1.2, y + 4) for x, y in pts], z) for pts, z in band(t0, t1, r - 20, r)],
                   tuple(int(v * 0.3) for v in kit.rgb(c)))
            g.fill(band(t0, t1, r - 20, r), (c, tuple(int(v * 0.62) for v in kit.rgb(c)), "v"), alpha=0.95)
            g.fill(band(t0, t1, r - 5, r - 1.5), WHITE, alpha=0.32)
        tip, a = at(part, r - 8), math.pi * (1 - part)
        nx, ny = math.sin(a) * 5, math.cos(a) * 5
        g.solid([([(cx - nx, cy - ny), tip, (cx + nx, cy + ny)], True)], ("#ffffff", "#c5d3e2", "v"), "#2b3a4c", 3)
        g.solid(kit.circle(cx, cy, 8.5), ("#ffffff", "#8397ad", "d"), "#1f2c3b", 3)

    def cards(self):
        """The VIX with its own recent closes, and one more figure beside it."""
        rows = self.p["cards"]
        if not rows:
            return
        t, line = rows[0], self.p.get("line")

        def title(r):
            return r["name"].upper() + (", LAST CLOSE:" if r.get("note") == "last close" else ":")
        w, h = 194, (150 if line else 76)

        def first(g):
            _line(g, 14, 11, w - 28, title(t), 16.5, PALE, 700)
            size = _line(g, 14, 32, 84, t["value"] or t["change"], 23, WHITE, 800)
            if t["value"]:
                x = 14 + g.width(t["value"], size, 800, "narrow") + 9
                _move(g, x, 34, w - 14 - x, t["change"], 19, t["name"])
            if line:
                self._closes(g, line, 14, 66, w - 28, 54)
                _line(g, 14, 127, w - 28, line["label"], 12.5, DIM, 600, "center", low=10.5)
        self.s.glass(w, h, first, turn((330, 456 if line else 490, w, h), yaw=10, roll=-3.5))
        if len(rows) > 1:
            t2, w2, h2 = rows[1], 190, 72

            def second(g):
                _line(g, 13, 10, w2 - 26, title(t2), 16, PALE, 700, low=10.5)
                if t2["value"]:
                    size = _line(g, 13, 33, 88, t2["value"], 22, WHITE, 800)
                    x = 13 + g.width(t2["value"], size, 800, "narrow") + 9
                    _move(g, x, 34, w2 - 13 - x, t2["change"], 19)
                else:
                    wide = _move(g, 13, 33, 90, t2["change"], 23)
                    if t2.get("note"):
                        _line(g, 13 + wide + 9, 37, w2 - 26 - wide - 9, t2["note"], 15, PALE, 600)
            self.s.glass(w2, h2, second, turn((534, 541, w2, h2), yaw=10, roll=-3.5))

    @staticmethod
    def _closes(g, line, x, y, w, h):
        """Real closes as a lit line on a small grid."""
        for i in range(5):
            g.line([(x, y + h * i / 4), (x + w, y + h * i / 4)], 0.6, "#7f9ab5", alpha=0.25)
        for i in range(9):
            g.line([(x + w * i / 8, y), (x + w * i / 8, y + h)], 0.6, "#7f9ab5", alpha=0.18)
        v = line["closes"]
        lo, span = min(v), (max(v) - min(v)) or 1.0
        pts = [(x + (w - 5) * i / (len(v) - 1), y + h - 3 - (c - lo) / span * (h - 6)) for i, c in enumerate(v)]
        g.fill([([(pts[0][0], y + h), *pts, (pts[-1][0], y + h)], True)], ("#9b8cf0", "#2b3a5c", "v"), alpha=0.28)
        g.line(pts, 2.4, ("#c4a8ff", "#8ed6ff", "d"), glow="#7f8cff")
        g.fill(kit.circle(*pts[-1], 4), WHITE)

    def risks(self):
        rows = self.p["risks"]
        if not rows:
            return
        w = 238
        probe, plan, need = Sprite(w, 300), [], 44
        room = 206 - need
        size2 = 13
        for many, half in [(k, z) for k in range(len(rows), 1, -1) for z in range(37, 25, -1)]:
            plan, need, size2 = [], 44, half / 2
            rows = self.p["risks"][:many]
            for r in rows:
                lines = probe.rows(r["title"], size2, 700, w - 44, "narrow", most=3)
                plan.append(lines)
                need += len(lines or [1] * 9) * size2 * 1.1 + (16 if r.get("detail") else 0) + 7
            if None not in plan and need - 44 <= room:
                break
        self.s.cut += [r["title"] for r in self.p["risks"][len(rows):]]
        h = max(130, need + 6)

        def draw(g):
            g.solid([([(15, 29), (25, 11), (35, 29)], True)], ("#ff7a6a", "#e03a30", "v"), "#5e0f0c", 2)
            g.text(22.2, 15, "!", 13, WHITE, 900)
            _line(g, 42, 11, w - 56, "KEY RISKS", 20, "#ff6f62", 800)
            y = 42
            for r, lines in zip(rows, plan):
                if lines is None:
                    size, lines = _fit(g, r["title"], size2, 700, w - 44, size2 * 3.4, 3, 1.1, size2)
                g.fill(kit.circle(20, y + size2 * 0.6, 2.4), PALE)
                y = g.block(30, y, w - 44, lines, size2, WHITE, 700, lh=1.1, align="left", family="narrow",
                            effects=_DARK)
                if r.get("detail"):
                    _line(g, 30, y, w - 44, r["detail"], 14, "#ffc98a", 600)
                    y += 16
                y += 7
        self.s.glass(w, h, draw, turn((934, 212, w, h), yaw=-16, roll=3.5))


def draw(plan):
    """The finished ``Stage`` for a checked plan."""
    p = _Picture(plan)
    p.room()
    p.roads()
    p.hero()
    p.movers()
    p.risks()
    p.flags()
    p.call()
    p.mood()
    p.cards()
    p.head()
    return p.s
