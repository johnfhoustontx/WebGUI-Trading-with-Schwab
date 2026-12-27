"""Draw one report or blog picture from its checked plan (``plan.py``).

The layout is the operator-approved mockup's: a bright glass panel over the
subject's own price chart and tickers, the message in the middle column (which
Instagram's grid keeps, ``card_draw.GRID_STRIP``) and one panel either side - an
object, bars, a price chart or a floor-and-ceiling gauge.
"""
from services.pictures import kit, objects
from services.pictures.kit import INK, WHITE

# base, light edge, deep (3D side), glow, highlight, dark = its headline is white
PALETTES = {
    "gold": ("#f6b82a", "#ffe9a0", "#a86c00", "#ffcf4a", "#ffeca0", False),
    "green": ("#3ed68e", "#b9ffdb", "#04603a", "#2fe39a", "#beffde", False),
    "sky": ("#3ebcf4", "#c9f1ff", "#04486b", "#5fd2ff", "#beeeff", False),
    "coral": ("#ff7668", "#ffd3cb", "#7a1510", "#ff7a6a", "#ffd6cc", False),
    "teal": ("#14b8b2", "#c2fff8", "#03514e", "#3fe8dc", "#b0fff6", True),
    "orange": ("#ff8a2c", "#ffdcae", "#7a3200", "#ffb060", "#ffd696", True),
    "pink": ("#f0427e", "#ffc4da", "#6d0630", "#ff6c9f", "#ffb0cc", True),
    "violet": ("#7a54f4", "#dccbff", "#1d0a63", "#a07dff", "#c4aaff", True),
    "red": ("#de262c", "#ffc2ba", "#5e0510", "#ff6a5e", "#ff8c7c", True),
}
GLASS = (26, 98, 1144, 494)
MID = (384, 432)
SIDES = {"left": (44, 318), "right": (838, 318)}
UP, DOWN = "#5ff0a4", "#ff6f64"
_SOFT = ((0, 1, 0, WHITE, 0.35),)
_DARK = ((0, 2, 2.5, (0, 0, 0), 0.6),)

BARS = {"navy": (("#26315f", "#161e45", "d"), "#0a0f28"), "white": (("#ffffff", "#dfe4f2", "d"), "#a9b1c9"),
        "red": (("#ff7d6f", "#e0342a", "d"), "#8f1610"), "orange": (("#ffa24d", "#ee6a10", "d"), "#a8470a")}


def _tone(value):
    v = str(value).strip()
    return DOWN if v[:1] in "−-–" else UP if v[:1] == "+" else "#e6f0fc"


class _Pic:
    def __init__(self, plan, bars):
        self.p, self.bars = plan, bars or {}
        self.base, self.light, self.deep, self.glow, self.hi, self.dark = PALETTES[plan["palette"]]
        self.s = kit.Scene(glow="#12243d")

    # ── words on the glass ───────────────────────────────────────────────────
    def words(self, x, y, w, h, text, sizes, weight=800, *, most=2, lh=1.08, white=None, align="center"):
        """Fitted lines; returns the y below them."""
        white = self.dark if white is None else white
        size, lines = self.s.fit(text, sizes, weight, w, h, lh=lh, most=most)
        return self.s.block(x, y, w, lines, size, WHITE if white else INK, weight, lh=lh, align=align,
                            effects=_DARK if white else _SOFT)

    # ── behind the glass ─────────────────────────────────────────────────────
    def back(self):
        s, back = self.s, self.p.get("background") or {}
        bars = self.bars.get("background")
        if bars:
            for x in (-196, 1096):
                for y in (150, 360):
                    def screen(sc, x=x, y=y):
                        sc.fill(kit.rect(x, y, 300, 190), "#0b1c33")
                        sc.stroke(kit.rect(x, y, 300, 190), 3, "#2d5480")
                        sc.candles(bars["rows"][-34:], x + 8, x + 292, y + 14, y + 176)
                    s.layer(screen, blur=0.7, alpha=0.85)
            s.candles(bars["rows"], 420, 1180, 36, 90)
            s.text(780, 8, f"{back.get('name', '')}, {bars['label']}", 18, "#dcebff", 700, align="right", w=400,
                   effects=((0, 1, 1.5, (0, 0, 0), 1),))
        for x, dx in ((330, -14), (400, -10), (470, -6), (540, 4), (610, 8), (690, 12), (780, 16), (860, 20)):
            s.line([(x, 592), (x, 610), (x + dx, 622), (x + dx, 640)], 2.5, self.glow, alpha=0.7)
        tiles = self.p.get("tickers") or []
        cells = [(self.p.get("tickers_when") or "", None)] + [(t["name"], t["value"]) for t in tiles] if tiles else []
        for i, (name, value) in enumerate(cells):
            x = 14 + i * 98
            s.fill(kit.rect(x, 12, 93, 68, 3), "#0b1c33")
            s.stroke(kit.rect(x, 12, 93, 68, 3), 1.2, "#24466c")
            if value is None:
                size, lines = s.fit(name, range(18, 12, -1), 700, 83, 52, lh=1.15, most=3)
                s.block(x + 5, 46 - len(lines) * size * 0.575, 83, lines, size, "#a9c4e6", 700, lh=1.15)
                continue
            for y, words, colour in ((20, name, "#e6f0fc"), (46, value, _tone(value))):
                size = next((z for z in range(20, 13, -1) if s.width(words, z, 700) <= 85), 0)
                if not size:
                    s.cut.append(words)
                    size = 13
                s.text(x, y, words, size, colour, 700, align="center", w=93)

    def glass(self):
        s = self.s
        x, y, w, h = GLASS
        box = kit.rect(x, y, w, h, 22)
        m, at = s._mask(box)
        s.shadow(m, at, 0, 18, 18, (0, 0, 0), 0.6)
        s.shadow(m, at, 0, 0, 15, self.base, 0.6)
        s.fill(box, self.base)
        s.clip(box, lambda c: (c.halo(x + 30, y - 10, 620, 380, self.hi, 0.75),
                               c.halo(x + w * 0.5, y + h, w * 0.6, 120, self.hi, 0.16)))
        s.stroke(kit.rect(x + 5, y + 5, w - 10, h - 10, 18), 4, WHITE, alpha=0.18)
        s.stroke(box, 3, self.light)

    # ── the message ──────────────────────────────────────────────────────────
    def middle(self):
        s, p = self.s, self.p
        x, w = MID
        white, ink = self.dark, WHITE if self.dark else INK
        s.text(x, 122, p["eyebrow"], next((z for z in range(24, 15, -1) if s.width(p["eyebrow"], z, 800) <= w), 16),
               ink, 800, align="center", w=w, effects=_DARK if white else _SOFT)
        top, floor = 158, 534
        hero, pill = p.get("hero"), p.get("verdict")
        need = 0
        if hero:
            need += 104 + (36 if hero.get("caption") else 0)
        if pill:
            need += 76
        subject = p.get("subject")
        if subject:
            size, lines = s.fit(subject, range(36, 23, -2), 900, w, 44, most=1)
            s.block(x, top, w, lines, size, ink, 900, effects=_DARK if white else _SOFT)
            top += size + 14
        room = floor - need - top - 14
        size, lines = s.fit(p["headline"], range(70, 37, -2), 900, w, room, lh=0.99, most=5, ls=-0.02)
        tall = len(lines) * size * 0.99
        slack = floor - need - top - tall
        y = top + min(slack * 0.4, 30)
        head = (((0, 7, 6, (0, 0, 0), 0.35), (1.4, 2.4, 0, self.deep, 1)) if white
                else ((0, 7, 6, (0, 0, 0), 0.25), (0, 1.3, 0, WHITE, 0.45)))
        y = s.block(x, y, w, lines, size, ink, 900, lh=0.99, ls=-0.02, effects=head)
        y = floor - need - max(0, (floor - need - y) * 0.35)
        if hero:
            most = 90 if set(hero["value"]) & set("gjpqy") else 108      # a tail needs room
            size = next(z for z in range(most, 39, -2) if z == 40 or s.width(hero["value"], z, 900, ls=-0.03) <= 462)
            if white:
                fx = ((0, 10, 10, (0, 0, 0), 0.45), (0, 0, 16, self.light, 0.8), (4, 6, 0, self.deep, 1),
                      (2.6, 4, 0, self.deep, 1), (1.3, 2, 0, self.deep, 1))
            else:
                fx = ((0, 6, 5, (0, 0, 0), 0.22), (0, 0, 14, WHITE, 0.95), (0, 0, 5, WHITE, 1))
            s.text(364, y + (104 - size) / 2, hero["value"], size, "#fff8dc" if white else INK, 900, align="center",
                   w=472, ls=-0.03, effects=fx)
            y += 106
            if hero.get("caption"):
                self.words(x, y + 5, w, 30, hero["caption"], range(26, 17, -1), 700, most=1)
                y += 36
        if pill:
            box = kit.rect(400, y + 8, 400, 58, 29)
            m, at = s._mask(box)
            s.shadow(m, at, 0, 12, 10)
            s.solid(box, ("#ffe98a", "#f7b91c", "v"), "#9a6500", 6, drop=False, edge="#fff3b8", edge_width=2)
            size = next(z for z in range(30, 17, -1) if z == 18 or s.width(pill, z, 900) <= 368)
            s.text(400, y + 37 - size * 0.56, pill, size, INK, 900, align="center", w=400)
        s.lockup(600, 552, ink)

    # ── the side panels ──────────────────────────────────────────────────────
    def side(self, where):
        panel = self.p.get(where)
        if panel:
            x, w = SIDES[where]
            getattr(self, "_" + panel["kind"])(panel, x, w, where)

    def _title(self, panel, x, w):
        y = self.words(x, 122, w, 62, panel["title"], range(30, 19, -1), 900, most=2)
        if panel.get("note"):
            y = self.words(x, y + 5, w, 46, panel["note"], range(20, 17, -1), 700, most=2)
        return y

    def _bars(self, panel, x, w, _where):
        s, rows = self.s, panel["bars"]
        y0 = self._title(panel, x, w) + 12
        n, y1 = len(rows), 578
        step = w / n
        bw = min(118, step * 0.76)
        size = min(24, 13 + int(step / 9))
        names = [s.fit(b["label"], range(size, 14, -1), 800, step - 4, 52, lh=1.06, most=2, split=True) for b in rows]
        lab = max(len(ls) * z * 1.06 for z, ls in names)
        vsize = min(36, *(next(z for z in range(36, 14, -1) if z == 15 or s.width(b["value"], z, 900, ls=-0.02)
                               <= step - 4) for b in rows))
        vals = [b["number"] for b in rows]
        hi, lo = max(0.0, *vals), min(0.0, *vals)
        has_up, has_dn = hi > 0, lo < 0
        # Names sit away from the bars: under the zero line for rises, over it for falls.
        a = y0 + (vsize + 8 if has_up else 0) + (lab + 10 if has_dn and not has_up else 0)
        b = y1 - (vsize + 12 if has_dn else 0) - (lab + 10 if has_up else 0)
        if has_up and has_dn:
            b = y1 - vsize - lab - 22
        k = (b - a) / ((hi - lo) or 1.0)
        zero = a + hi * k
        for i, (row, (nsize, lines)) in enumerate(zip(rows, names)):
            cx, v = x + step * (i + 0.5), row["number"]
            hgt = max(5, abs(v) * k)
            tone = row.get("tone") or ("red" if v < 0 and self.p["palette"] not in ("red", "coral") else "navy")
            paint, side = BARS[tone]
            top = zero - hgt if v >= 0 else zero
            s.solid(kit.rect(cx - bw / 2, top, bw, hgt, 6), paint, side, 6)
            vy = top - vsize - 8 if v >= 0 else zero + hgt + 9
            s.text(cx - step / 2, vy, row["value"], vsize, WHITE if self.dark else INK, 900, align="center", w=step,
                   ls=-0.02, effects=_DARK if self.dark else _SOFT)
            ly = zero + 12 if v >= 0 else (vy + vsize + 5 if has_up else zero - 8 - len(lines) * nsize * 1.06)
            s.block(cx - step / 2, ly, step, lines, nsize, WHITE if self.dark else INK, 800, lh=1.06,
                    effects=_DARK if self.dark else _SOFT)
        s.line([(x + 2, zero), (x + w - 2, zero)], 4.5, WHITE if self.dark else INK)

    def _object(self, panel, x, w, _where):
        s = self.s
        ox, oy = x + (w - 320) / 2, 124
        if panel.get("shapes"):
            objects.custom(s, ox, oy, panel["shapes"])
        else:
            objects.READY[panel["name"]](s, ox, oy, **(
                {"keyhole": False} if panel["name"] == "shield" and panel.get("value") else {}))
        if panel.get("value"):
            size = next(z for z in range(48, 23, -1) if z == 24 or s.width(panel["value"], z, 900, ls=-0.02) <= 172)
            s.text(x, oy + 158 - size * 0.55, panel["value"], size, WHITE, 900, align="center", w=w, ls=-0.02,
                   effects=((0, 3, 4, (0, 0, 0), 0.9), (0, 0, 3, (0, 0, 0), 0.7)))
        y = self.words(x, 462, w, 62, panel["title"], range(32, 19, -1), 900, most=2)
        if panel.get("note"):
            self.words(x, y + 5, w, 584 - y - 5, panel["note"], range(21, 17, -1), 700, most=2)

    def _price(self, panel, x, w, where):
        s, bars = self.s, self.bars.get(where)
        y = self._title(panel, x, w) + 12
        s.solid(kit.rect(x, y, w, 540 - y, 12), ("#1a2450", "#10183a", "v"), "#080c20", 6)
        s.candles(bars["rows"], x + 16, x + w - 16, y + 18, 522)
        self.words(x, 552, w, 26, f"{panel['price_name']}, {bars['label']}", range(20, 14, -1), 700, most=1)

    def _range(self, panel, x, w, _where):
        s = self.s
        y0 = self._title(panel, x, w) + 14
        lo, hi, now = (panel[k]["number"] for k in ("floor", "ceiling", "now"))
        a, b = y0 + 58, 578 - 58
        for y, key, word, c in ((y0, "ceiling", "Ceiling", (("#ff8cc2", "#ff4f9e", "v"), "#a01e5e")),
                                (578 - 46, "floor", "Floor", (("#ffdf74", "#ffc21f", "v"), "#9a6500"))):
            s.solid(kit.rect(x, y, w, 44, 9), c[0], c[1], 5)
            t = f"{word} {panel[key]['value']}"
            size = next(z for z in range(28, 15, -1) if z == 16 or s.width(t, z, 900) <= w - 20)
            s.text(x, y + 22 - size * 0.56, t, size, INK, 900, align="center", w=w)
        y = b - (now - lo) / (hi - lo) * (b - a)
        cx = x + w * 0.24
        s.line([(cx, a - 4), (cx, b + 4)], 4, WHITE, alpha=0.65)
        s.solid(kit.circle(cx, y, 24), ("#c8ffe2", "#0c8a50", "d"), "#064d2c", 4)
        ty = min(max(y - 24, a), b - 50)
        self.words(x + w * 0.38, ty, w * 0.6, 34, panel["now"]["value"], range(34, 19, -1), 900, most=1, align="left")
        self.words(x + w * 0.38, ty + 34, w * 0.6, 24, panel["now"].get("label") or "Now", range(20, 14, -1), 700,
                   most=1, align="left")


def draw(plan, bars=None):
    """The finished ``Scene`` for a plan ``plan.check`` has accepted. ``bars`` holds
    the price rows by place: ``background``, ``left``, ``right``."""
    p = _Pic(plan, bars)
    p.back()
    p.glass()
    for where in ("left", "right"):
        p.side(where)
    p.middle()
    return p.s
