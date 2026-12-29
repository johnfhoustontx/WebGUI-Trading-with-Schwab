"""Depth for the report picture: tilted glass, solid slabs, a floor and ribbons.

Built on ``kit.Scene``. A ``Sprite`` is a flat, see-through drawing; a ``Stage``
is the finished picture, and stands sprites up in perspective (``glass``,
``slab``), and lays a lit floor (``Camera``) and roads of glass (``track``).
Words are drawn flat, then turned with the thing they sit on, so they stay sharp.
Pillow and numpy only.
"""
import math

import numpy as np

from services.pictures import kit

S = kit.S


def turn(rect, yaw=0.0, pitch=0.0, roll=0.0, far=1500.0):
    """The four corners of ``rect`` (x, y, w, h) after turning it about its middle,
    seen in perspective from ``far`` px away. Degrees."""
    x, y, w, h = rect
    a, b, c = (math.radians(v) for v in (yaw, pitch, roll))
    out = []
    for u, v in ((-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2)):
        u, v = u * math.cos(c) - v * math.sin(c), u * math.sin(c) + v * math.cos(c)
        v, z = v * math.cos(b), -v * math.sin(b)
        u, z = u * math.cos(a) + z * math.sin(a), z * math.cos(a) - u * math.sin(a)
        k = far / (far + z)
        out.append((x + w / 2 + u * k, y + h / 2 + v * k))
    return out


def _homography(quad, w, h):
    """The eight numbers Pillow needs to carry a ``w`` x ``h`` sprite onto ``quad``."""
    rows, ans = [], []
    for (X, Y), (u, v) in zip(quad, ((0, 0), (w, 0), (w, h), (0, h))):
        rows += [[X, Y, 1, 0, 0, 0, -u * X, -u * Y], [0, 0, 0, X, Y, 1, -v * X, -v * Y]]
        ans += [u, v]
    return np.linalg.solve(np.array(rows, float), np.array(ans, float))


class Sprite(kit.Scene):
    """A flat drawing of its own size with nothing behind it. Its pixels carry
    their own coverage, so it can be laid over anything."""

    def __init__(self, w, h):
        from PIL import Image
        self.w, self.h = w, h
        self.im = Image.new("RGBA", (int(w * S), int(h * S)), (0, 0, 0, 0))
        self.drawn, self.cut = [], []


class Camera:
    """A camera over the floor. World points are (right, up, away)."""

    def __init__(self, cx=600, cy=250, zoom=760, tilt=20, height=2.1):
        self.cx, self.cy, self.zoom, self.height = cx, cy, zoom, height
        self.c, self.s = math.cos(math.radians(tilt)), math.sin(math.radians(tilt))

    def __call__(self, pts):
        p = np.asarray(pts, float)
        x, y, z = p[:, 0], p[:, 1] - self.height, p[:, 2]
        away = np.maximum(z * self.c - y * self.s, 0.05)
        up = y * self.c + z * self.s
        return np.stack([self.cx + self.zoom * x / away, self.cy - self.zoom * up / away], 1)


class Stage(kit.Scene):
    # ── light ────────────────────────────────────────────────────────────────
    def glow(self, mask, at, blur, colour, alpha=1.0):
        """Light added to what is there, the way a neon tube lights a room."""
        from PIL import Image, ImageChops, ImageFilter
        p = int(blur * S * 2.6) + 2
        big = Image.new("L", (mask.width + 2 * p, mask.height + 2 * p), 0)
        big.paste(mask, (p, p))
        if blur:
            big = big.filter(ImageFilter.GaussianBlur(blur * S))
        x, y = at[0] - p, at[1] - p
        x0, y0 = max(0, x), max(0, y)
        x1, y1 = min(self.im.width, x + big.width), min(self.im.height, y + big.height)
        if x1 <= x0 or y1 <= y0:
            return
        big = big.crop((x0 - x, y0 - y, x1 - x, y1 - y))
        lit = Image.merge("RGB", [big.point(lambda v, c=c: int(v * c / 255 * alpha)) for c in kit.rgb(colour)])
        box = (x0, y0, x1, y1)
        self.im.paste(ImageChops.add(self.im.crop(box), lit), box)

    def neon(self, subs, width, colour, *, blur=6, power=0.9, core="#ffffff", heart=0.55):
        """A glowing tube along ``subs``."""
        m, at = self._mask(subs, stroke=width)
        self.glow(m, at, blur * 2.2, colour, power * 0.7)
        self.glow(m, at, blur * 0.7, colour, power)
        self._lay(self._paint(colour, m.size), m, at)
        if heart:
            m, at = self._mask(subs, stroke=max(0.7, width * 0.4))
            self._lay(self._paint(core, m.size), m, at, heart)

    # ── standing a sprite up ─────────────────────────────────────────────────
    def _warp(self, im, quad):
        """``im`` carried onto ``quad`` (layout px): ``(image, (x, y))`` in file px."""
        from PIL import Image
        q = [(x * S, y * S) for x, y in quad]
        x0, y0 = (int(math.floor(min(p[i] for p in q))) - 2 for i in (0, 1))
        x1, y1 = (int(math.ceil(max(p[i] for p in q))) + 2 for i in (0, 1))
        k = _homography([(x - x0, y - y0) for x, y in q], im.width, im.height)
        # A sprite's colours already carry its coverage. Pillow would multiply an RGBA
        # image by it once more, which leaves rings and rough edges: call it RGBX.
        mode = im.mode
        if mode == "RGBA":
            im = Image.frombytes("RGBX", im.size, im.tobytes())
        out = im.transform((x1 - x0, y1 - y0), Image.Transform.PERSPECTIVE, tuple(k), Image.Resampling.BICUBIC)
        return (Image.frombytes("RGBA", out.size, out.tobytes()) if mode == "RGBA" else out), (x0, y0)

    def _over(self, im, at, alpha=1.0):
        """Lay an image that carries its own coverage (premultiplied) on the picture."""
        x0, y0 = max(0, at[0]), max(0, at[1])
        x1, y1 = min(self.im.width, at[0] + im.width), min(self.im.height, at[1] + im.height)
        if x1 <= x0 or y1 <= y0:
            return
        from PIL import Image
        top = np.asarray(im.crop((x0 - at[0], y0 - at[1], x1 - at[0], y1 - at[1])), np.float32) * alpha
        under = np.asarray(self.im.crop((x0, y0, x1, y1)), np.float32)
        out = top[..., :3] + under * (1 - top[..., 3:] / 255)
        self.im.paste(Image.fromarray(np.clip(out, 0, 255).astype(np.uint8)), (x0, y0))

    def slab(self, sprite, quad, depth, side, *, shadow=0.6, glow=None):
        """A sprite as a solid thing: ``depth`` (dx, dy) of ``side`` colour behind it."""
        im, at = self._warp(sprite.im, quad)
        mask = im.getchannel("A")
        n = max(1, int(max(abs(depth[0]), abs(depth[1])) * S))
        if shadow:
            self.shadow(mask, at, depth[0] + 4, depth[1] + 14, 13, (0, 0, 0), shadow)
        if glow:
            self.glow(mask, at, 20, glow, 0.55)
        a, b = kit.rgb(side[0]), kit.rgb(side[1])
        for i in range(n, 0, -1):
            t = i / n
            paint = tuple(int(b[c] * t + a[c] * (1 - t)) for c in range(3))
            self.im.paste(paint, (at[0] + int(depth[0] * S * t), at[1] + int(depth[1] * S * t)), mask)
        self._over(im, at)

    def glass(self, w, h, draw, quad, *, edge="#9cc4e8", tint="#1b2a3f", density=0.70, r=12, depth=(4, 5),
              power=0.45, legs=()):
        """A pane of frosted glass on ``quad``: what is behind it blurred through it,
        a lit rim, a solid edge, and ``draw(sprite)`` on its face."""
        from PIL import Image, ImageFilter
        box = kit.rect(1.5, 1.5, w - 3, h - 3, r)
        for foot in legs:                    # a pointer from the pane to what it speaks of
            self.fill([(list(foot), True)], (tint, "#5d7a97", "v"), alpha=0.9)
            self.stroke([([foot[0], foot[1], foot[2]], False)], 1.3, edge, alpha=0.8)
        plate = Sprite(w, h)
        plate.fill(box, "#ffffff")
        shape, at = self._warp(plate.im.getchannel("A"), quad)
        rim = Sprite(w, h)
        rim.stroke(box, 1.5, "#ffffff")
        rim_mask, _ = self._warp(rim.im.getchannel("A"), quad)
        self.shadow(shape, at, 8, 18, 16, (0, 0, 0), 0.62)
        self.glow(rim_mask, at, 14, edge, 0.75 * power)
        n = max(1, int(max(abs(depth[0]), abs(depth[1])) * S))
        base = kit.rgb(edge)
        for i in range(n, 0, -1):
            t = i / n
            k = 0.26 + 0.34 * (1 - t)
            self.im.paste(tuple(int(c * k) for c in base),
                          (at[0] + int(depth[0] * S * t), at[1] + int(depth[1] * S * t)), shape)
        area = (at[0], at[1], at[0] + shape.width, at[1] + shape.height)
        soft = self.im.crop(area).filter(ImageFilter.GaussianBlur(9 * S))
        pane = np.asarray(soft, np.float32) * (1 - density) + np.array(kit.rgb(tint), np.float32) * density
        pane += np.random.default_rng(7).normal(0, 1.1, pane.shape[:2] + (1,))        # grain hides colour steps
        self.im.paste(Image.fromarray(np.clip(pane, 0, 255).astype(np.uint8)), at[:2], shape)
        face = Sprite(w, h)

        def shine(s):
            s.halo(w * 0.18, -h * 0.05, w * 0.75, h * 0.6, "#bfe9ff", 0.20)
            s.fill([([(w * 0.62, 0), (w * 0.80, 0), (w * 0.50, h), (w * 0.32, h)], True)], "#ffffff", alpha=0.035)
            s.halo(w * 0.9, h * 1.02, w * 0.6, h * 0.35, edge, 0.16)
        face.clip(box, shine)
        face.stroke(box, 1.4, ("#ffffff", edge, "d"), alpha=0.9)
        face.stroke(kit.rect(4, 4, w - 8, h - 8, max(2, r - 3)), 0.6, "#ffffff", alpha=0.10)
        draw(face)
        self.cut += face.cut
        self.drawn += [(s, *self._where(quad, w, h, x0, y0, x1, y1)) for s, x0, y0, x1, y1 in face.drawn]
        im, spot = self._warp(face.im, quad)
        self._over(im, spot)
        self.glow(rim_mask, at, 2.5, edge, 0.5 * power)

    @staticmethod
    def _where(quad, w, h, x0, y0, x1, y1):
        """Where a word on a sprite landed on the picture."""
        k = np.linalg.inv(np.append(_homography(quad, w, h), 1).reshape(3, 3))
        p = k @ np.array([[x0, x1, x1, x0], [y0, y0, y1, y1], [1, 1, 1, 1]], float)
        xs, ys = p[0] / p[2], p[1] / p[2]
        return float(xs.min()), float(ys.min()), float(xs.max()), float(ys.max())

    def lay(self, sprite, quad):
        """A sprite in perspective with no body of its own."""
        im, at = self._warp(sprite.im, quad)
        self._over(im, at)
        self.cut += sprite.cut
        self.drawn += [(s, *self._where(quad, sprite.w, sprite.h, *box)) for s, *box in sprite.drawn]

    # ── the room ─────────────────────────────────────────────────────────────
    def ground(self, top, bottom):
        self.im.paste(self._paint((top, bottom, "v"), self.im.size))

    def floor(self, cam, colour, step=0.5, wide=9, near=0.6, deep=15.0, alpha=0.6):
        """A lit grid on the ground, fading away from the camera."""
        from PIL import Image, ImageDraw
        k = 2
        size = (self.im.width * k // 2, self.im.height * k // 2)
        lines = Image.new("L", size, 0)
        d = ImageDraw.Draw(lines)
        f = S * k / 2
        for i in range(int(-wide / step), int(wide / step) + 1):
            a, b = cam([(i * step, 0, near), (i * step, 0, deep)])
            d.line([tuple(a * f), tuple(b * f)], fill=255 if i % 4 == 0 else 130, width=2 if i % 4 == 0 else 1)
        z, j = near, 0
        while z < deep:
            a, b = cam([(-wide, 0, z), (wide, 0, z)])
            d.line([tuple(a * f), tuple(b * f)], fill=int((255 if j % 4 == 0 else 130) * max(0, 1 - z / deep)),
                   width=2 if j % 4 == 0 else 1)
            z, j = z + step, j + 1
        lines = lines.resize(self.im.size, Image.Resampling.LANCZOS)
        far = cam([(0, 0, deep)])[0][1] * S
        fade = np.clip((np.arange(self.im.height) - far) / (self.im.height - far), 0, 1) ** 0.8
        m = Image.fromarray((np.asarray(lines, np.float32) * fade[:, None] * alpha).astype(np.uint8))
        self.glow(m, (0, 0), 3, colour, 0.8)
        self.glow(m, (0, 0), 0, colour, 1.0)

    def track(self, line, widths, face, edge, *, skew=0.45, thick=9, alpha=0.8, power=0.8, dashes=True):
        """A road of glass along ``line`` (layout px), seen from above and to the side:
        its two edges, a lit surface, a solid front and a dashed middle."""
        from PIL import Image, ImageDraw
        line = np.asarray(line, float)
        half = np.asarray(widths, float)[:, None] / 2 * np.array([[skew, 1.0]])
        far, near = line - half, line + half
        way = np.gradient(line, axis=0)
        slope = way[:, 1] / (np.abs(way[:, 0]) + 1e-6)
        k = S * 2
        size = (self.im.width * 2, self.im.height * 2)
        body, light, front = (Image.new("L", size, 0) for _ in range(3))
        db, dl, df = ImageDraw.Draw(body), ImageDraw.Draw(light), ImageDraw.Draw(front)
        for i in range(len(line) - 1):
            quad = [tuple(p * k) for p in (far[i], far[i + 1], near[i + 1], near[i])]
            db.polygon(quad, fill=255)
            # A slope that faces the light shines; one that turns away does not.
            dl.polygon(quad, fill=int(np.clip(105 - 210 * slope[i], 0, 235)))
            down = np.array([0, thick])
            df.polygon([tuple(p * k) for p in (near[i], near[i + 1], near[i + 1] + down, near[i] + down)], fill=255)
        body, light, front = (m.resize(self.im.size, Image.Resampling.BOX) for m in (body, light, front))
        self.shadow(body, (0, 0), 4, 26, 15, (0, 0, 0), 0.55)
        self.glow(body, (0, 0), 16, edge, 0.30 * power)
        self._lay(self._paint(tuple(int(c * 0.42) for c in kit.rgb(edge)), self.im.size), front, (0, 0), 0.96)
        self._lay(self._paint(face, self.im.size), body, (0, 0), alpha)
        self._lay(self._paint("#ffffff", self.im.size), light, (0, 0), 0.34)
        for side, power_ in ((far, 0.55), (near, 1.0)):
            self.neon([([tuple(p) for p in side], False)], 1.7, edge, blur=4, power=power * power_, heart=0.6)
        self.line([tuple(p) for p in near + [0, thick]], 1, edge, alpha=0.6)
        if dashes:
            for i in range(2, len(line) - 3, 6):
                self.line([tuple(p) for p in line[i:i + 3]], 1.4, "#ffffff", alpha=0.6)
        return far, near
