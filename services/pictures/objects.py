"""The large glossy object on a picture: a few drawn here, any other from outlines.

An object is drawn in a 320 x 320 box whose corner is ``x``, ``y`` and returns
nothing. ``READY`` names the ones a picture-maker can ask for by name; for
anything else it sends ``shapes`` - SVG path outlines on the same 320 grid - and
``custom`` gives them the same solid sides, light and shadow.
"""
from services.pictures import kit

NAVY = ("#33407a", "#121938", "d")
GOLD = ("#fff0a0", "#f2a900", "d")
STEEL = ("#ffffff", "#aab6d6", "v")
RED = ("#ff7d6f", "#d9281e", "d")


def _at(d, x, y, k=1.0, **kw):
    return kit.place(kit.path(d), x, y, k, **kw)


def chip(s, x, y, fill=None):
    pins = "".join(f"M{66 + i * 44} 8V48M{66 + i * 44} 252V292M8 {66 + i * 44}H48M252 {66 + i * 44}H292"
                   for i in range(5))
    x, y, k = x + 5, y + 5, 1.03
    s.stroke(_at(pins, x + 4, y + 5, k), 15, "#7a5200")
    s.stroke(_at(pins, x, y, k), 13, "#ffd978")
    s.solid(kit.place(kit.rect(42, 42, 212, 212, 18), x, y, k), NAVY, "#060a1c", 9, edge="#6c80d0")
    s.stroke(kit.place(kit.rect(58, 58, 180, 180, 9), x, y, k), 1.6, "#5a6aa5")


def shield(s, x, y, keyhole=True):
    s.solid(_at("M160 4L302 50V188C302 274 244 326 160 318C76 326 18 274 18 188V50Z", x, y - 4, 1.0),
            ("#4b5fb8", "#121938", "d"), "#070b1e", 9, edge="#a9baff")
    s.fill(_at("M160 40L270 76V188C270 250 226 284 160 288C94 284 50 250 50 188V76Z", x, y - 4),
           ("#5f8bff", "#1c2f9c", "d"))
    if not keyhole:              # a figure is printed there instead
        return
    s.solid(_at("M160 104A40 40 0 0 1 180 178L192 246H128L140 178A40 40 0 0 1 160 104Z", x, y - 6),
            GOLD, "#8a5a00", 5, drop=False)


def house(s, x, y):
    s.solid(_at("M236 40H270V110H236Z", x, y), RED, "#8f1710", 6)
    s.solid(_at("M46 140L160 44L274 140V304H46Z", x, y), ("#4b5fb8", "#121938", "d"), "#070b1e", 8,
            edge="#a9baff")
    roof = _at("M22 156L160 34L298 156", x, y)
    s.stroke(kit.place(roof, 3, 8), 28, "#8f1710")
    s.stroke(roof, 26, "#ee4a3c")
    s.stroke(_at("M22 148L160 26L298 148", x, y), 3.5, "#ffc0b8")
    s.solid(_at("M132 210H188V304H132Z", x, y), GOLD, "#8a5a00", 4, drop=False)


def bond(s, x, y):
    turn = dict(turn=-3, about=(160, 160))
    s.solid(kit.place(kit.rect(18, 4, 284, 312, 11), x, y, **turn), ("#fffef6", "#f4e3b0", "d"), "#8d7432", 8)
    s.stroke(kit.place(kit.rect(29, 15, 262, 290, 7), x, y, **turn), 6, "#0d7a63")
    s.stroke(kit.place(kit.rect(38, 24, 244, 272, 4), x, y, **turn), 1.8, "#0d7a63")
    s.fill(_at("M142 252L130 296L149 286L160 298L168 256ZM178 252L192 296L173 286L162 298L156 256Z", x, y, **turn),
           "#d9372c")
    s.solid(kit.place(kit.circle(160, 240, 34), x, y, **turn), GOLD, "#a87400", 4, drop=False, edge="#b47a00",
            edge_width=2)
    s.stroke(_at("M145 241l11 11 20-23", x, y, **turn), 7, "#7a5200")


def ribbon(s, x, y):
    """A folded ribbon arrow, falling."""
    s.fill(_at("M62 40V26Q62 4 92 4H120Q90 8 90 40Z", x, y), "#a3190f", drop=True)
    s.solid(_at("M90 210V40Q90 4 74 4H202Q232 4 232 40V210H272L161 314L50 210Z", x, y),
            ("#ff8a78", "#f03a2b", "v"), "#a3190f", 7, edge="#ff9c8c", edge_width=2)


def rise(s, x, y):
    """The same arrow, climbing."""
    s.solid(_at("M90 104V314H232V104H272L161 4L50 104Z", x, y), ("#7dffb8", "#16a863", "v"), "#08633a", 8,
            edge="#c8ffe0", edge_width=2)


def gavel(s, x, y):
    turn = dict(turn=-32, about=(160, 130))
    s.solid(_at("M148 150H172V300Q160 314 148 300Z", x + 20, y - 8, **turn), GOLD, "#8a5a00", 6)
    s.solid(kit.place(kit.rect(76, 92, 168, 78, 8), x, y - 14, **turn), ("#a86c3a", "#5e3312", "v"), "#33190a", 8)
    for a in (62, 224):
        s.solid(kit.place(kit.rect(a, 82, 34, 98, 9), x, y - 14, **turn), GOLD, "#8a5a00", 6, drop=False)
    s.solid(kit.place(kit.rect(30, 270, 190, 40, 9), x, y), ("#a86c3a", "#5e3312", "v"), "#33190a", 7)


def barrel(s, x, y):
    s.solid(_at("M66 30Q160 4 254 30Q276 160 254 290Q160 316 66 290Q44 160 66 30Z", x, y),
            ("#4b5fb8", "#121938", "d"), "#070b1e", 10, edge="#a9baff")
    for v in (92, 160, 228):
        s.stroke(_at(f"M58 {v}Q160 {v + 26} 262 {v}", x, y), 9, "#8ea2ee")
    s.solid(_at("M160 96C192 140 204 164 204 186A44 44 0 0 1 116 186C116 164 128 140 160 96Z", x, y), GOLD,
            "#8a5a00", 5)


def bank(s, x, y):
    s.solid(_at("M160 16L300 92V118H20V92Z", x, y), ("#ffffff", "#c6d0ea", "v"), "#6d7aa4", 8)
    for i in range(4):
        s.solid(kit.place(kit.rect(48 + i * 62, 128, 38, 120, 4), x, y), ("#ffffff", "#c6d0ea", "v"), "#6d7aa4", 5)
    s.solid(kit.place(kit.rect(22, 256, 276, 26, 4), x, y), ("#ffffff", "#c6d0ea", "v"), "#6d7aa4", 6)
    s.solid(kit.place(kit.rect(6, 288, 308, 24, 4), x, y), ("#ffffff", "#c6d0ea", "v"), "#6d7aa4", 6)
    s.solid(kit.place(kit.circle(160, 76, 20), x, y), GOLD, "#8a5a00", 3, drop=False)


def bolt(s, x, y):
    s.solid(_at("M196 6L62 176H146L112 314L262 130H172Z", x, y), GOLD, "#8a5a00", 10, edge="#fff8d0")


def calendar(s, x, y):
    s.solid(kit.place(kit.rect(24, 34, 272, 270, 20), x, y), STEEL, "#6d7aa4", 9)
    s.fill(_at("M24 100V54A20 20 0 0 1 44 34H276A20 20 0 0 1 296 54V100Z", x, y), RED)
    for a in (92, 228):
        s.solid(kit.place(kit.rect(a - 9, 10, 18, 50, 9), x, y), NAVY, "#060a1c", 4, drop=False)
    for r in range(3):
        for c in range(4):
            s.fill(kit.place(kit.rect(52 + c * 57, 124 + r * 57, 42, 40, 7), x, y), "#c3cce6")


READY = {"chip": chip, "shield": shield, "house": house, "bond": bond, "falling arrow": ribbon,
         "rising arrow": rise, "gavel": gavel, "oil barrel": barrel, "bank": bank, "power": bolt,
         "calendar": calendar}


def custom(s, x, y, shapes):
    """A maker's own outlines, back to front. The first solid ones carry the
    shadow and the side; later ones lie on top of them."""
    for i, sh in enumerate(shapes):
        subs = kit.place(kit.path(sh["d"]), x, y)
        fill, edge = sh.get("fill"), sh.get("stroke")
        if fill:
            dark = tuple(int(v * 0.4) for v in kit.rgb(sh.get("fill2") or fill))
            deep = 9 if i == 0 else int(sh.get("depth") or 0)
            paint = (fill, sh.get("fill2") or fill, "d")
            if deep:
                s.solid(subs, paint, dark, deep, drop=i == 0)
            else:
                s.fill(subs, paint)
        if edge:
            s.stroke(subs, float(sh.get("width") or 3), edge)
