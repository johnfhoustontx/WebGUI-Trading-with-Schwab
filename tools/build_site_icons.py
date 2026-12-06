"""Draw the site's raster icons and share image in the app's colours (audit UI-03).

    python tools/build_site_icons.py

Writes ``deploy/site/favicon.ico`` (16/32/48), ``deploy/site/apple-touch-icon.png``
(180) and ``deploy/site/assets/social.png`` (1200 x 630, the link preview).
Colours come from the tracked ``config/theme.toml`` (the same keys
``shared/site_tokens.py`` maps), the type from the self-hosted fonts in
``webgui/static/fonts/``. Rerun it when the accent or the copy changes, and
commit what it writes. Drawn with Pillow at 4x and scaled down, so the edges
are smooth without an SVG renderer.

The mark's geometry is the favicon's (small optical size) for the icons and
mark.svg's (large) for the share image; both are in viewBox units of 64.
"""
import pathlib
import sys
import tomllib

from PIL import Image, ImageDraw, ImageFont

ROOT = pathlib.Path(__file__).resolve().parents[1]
SITE = ROOT / "deploy" / "site"
FONTS = ROOT / "webgui" / "static" / "fonts"
SS = 4  # supersampling factor

# (rule x, y, w, h), (upper chevron points, width), (lower chevron points, width)
SMALL = ((10, 30, 44, 4), (((22, 12), (32, 23.5), (42, 12)), 6.0),
         (((22, 52), (32, 41), (42, 52)), 7.5))
LARGE = ((5, 30.75, 54, 2.5), (((20, 11), (32, 23), (44, 11)), 4.6),
         (((20, 53), (32, 41), (44, 53)), 6.2))

# The share image's copy, as the site shipped it.
HEADLINE = ("This one shows you", "who has to trade next.")
SUBLINE = "Dealer hedging pressure, measured — on your own machine."
FOOT_LEFT, FOOT_RIGHT = "neuralstrike.co", "Paper positions only"


def colours():
    with open(ROOT / "config" / "theme.toml", "rb") as fh:
        t = tomllib.load(fh)
    return {"bg": t["palette"]["page_bg2"], "text": t["palette"]["title"],
            "muted": t["palette"]["muted"], "accent": t["menu"]["accent"],
            "name_a": t["brand"]["name_a"], "name_b": t["brand"]["name_b"]}


def _rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _mix(a, b, share):
    """``share`` of colour ``a`` over ``b``."""
    return tuple(round(x * share + y * (1 - share)) for x, y in zip(_rgb(a), _rgb(b)))


def _stroke(draw, pts, width, colour):
    """A polyline with round caps and joins."""
    draw.line(pts, fill=colour, width=round(width), joint="curve")
    r = width / 2
    for x, y in pts:
        draw.ellipse((x - r, y - r, x + r, y + r), fill=colour)


def draw_mark(draw, geometry, ox, oy, scale, c):
    (rx, ry, rw, rh), (up, wu), (down, wd) = geometry
    draw.rounded_rectangle((ox + rx * scale, oy + ry * scale,
                            ox + (rx + rw) * scale, oy + (ry + rh) * scale),
                           radius=rh * scale / 2, fill=_rgb(c["accent"]))
    for pts, w in ((up, wu), (down, wd)):
        _stroke(draw, [(ox + x * scale, oy + y * scale) for x, y in pts],
                w * scale, _rgb(c["text"]))


def icon(size, c, rounded=True):
    """The favicon tile: a rounded square in the page colour, the small mark.
    ``rounded=False`` fills the square (iOS rounds a touch icon itself)."""
    n = size * SS
    im = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    s = n / 64
    d.rounded_rectangle((0, 0, n - 1, n - 1), radius=14 * s if rounded else 0,
                        fill=_rgb(c["bg"]))
    draw_mark(d, SMALL, 0, 0, s, c)
    return im.resize((size, size), Image.LANCZOS)


def _font(name, px, weight=None):
    f = ImageFont.truetype(str(FONTS / name), px)
    if weight is not None:
        f.set_variation_by_axes([weight])
    return f


def _tracked(draw, xy, text, font, fill, tracking):
    x, y = xy
    for ch in text:
        draw.text((x, y), ch, font=font, fill=fill)
        x += draw.textlength(ch, font=font) + tracking
    return x


def social(c):
    W, H = 1200 * SS, 630 * SS
    im = Image.new("RGB", (W, H), _rgb(c["bg"]))
    d = ImageDraw.Draw(im)
    k = SS
    draw_mark(d, LARGE, 82 * k, 66 * k, 52 * k / 64, c)
    brand = _font("montserrat-800-latin.woff2", 24 * k)
    x = _tracked(d, (160 * k, 79 * k), c["name_a"].upper(), brand,
                 _rgb(c["text"]), 0.14 * 24 * k)
    _tracked(d, (x, 79 * k), c["name_b"].upper(), brand, _rgb(c["accent"]), 0.14 * 24 * k)
    head = _font("ibm-plex-sans-latin.woff2", 64 * k, weight=500)
    d.text((82 * k, 176 * k), HEADLINE[0], font=head, fill=_rgb(c["text"]))
    d.text((82 * k, 256 * k), HEADLINE[1], font=head, fill=_rgb(c["accent"]))
    sub = _font("ibm-plex-sans-latin.woff2", 26 * k, weight=400)
    d.text((82 * k, 362 * k), SUBLINE, font=sub, fill=_rgb(c["muted"]))
    d.line((82 * k, 505 * k, 1118 * k, 505 * k),
           fill=_mix(c["text"], c["bg"], 0.16), width=k)
    foot = _font("ibm-plex-sans-latin.woff2", 22 * k, weight=500)
    d.text((82 * k, 536 * k), FOOT_LEFT, font=foot, fill=_rgb(c["text"]))
    foot_r = _font("ibm-plex-sans-latin.woff2", 22 * k, weight=400)
    d.text((1118 * k - d.textlength(FOOT_RIGHT, font=foot_r), 536 * k), FOOT_RIGHT,
           font=foot_r, fill=_rgb(c["muted"]))
    return im.resize((1200, 630), Image.LANCZOS)


def main():
    c = colours()
    icon(48, c).save(SITE / "favicon.ico", sizes=[(16, 16), (32, 32), (48, 48)])
    icon(180, c, rounded=False).convert("RGB").save(SITE / "apple-touch-icon.png", optimize=True)
    social(c).save(SITE / "assets" / "social.png", optimize=True)
    print("wrote favicon.ico, apple-touch-icon.png, assets/social.png")
    return 0


if __name__ == "__main__":
    sys.exit(main())
