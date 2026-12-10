"""The Desk's Regime tile: five glass slabs, one per regime, in a row.

It replaced the Regime needle gauge on 2026-12-02, by request, from a short
reference animation: five bevelled glass slabs, Balanced - Whipsaw - Trending -
Breakout - Stressed, each with its icon, its name and what the tape does in it,
and a highlight that runs across them one after another. The slabs are drawn
in 3D as the reference is, by request: a light bevel along the top face, a dark
lip under it for the slab's thickness, chamfered ends on the outer two, a glow
round the lit one and its colour reflected on the floor beneath it.

A highlight that never stopped would hide the reading, so the operator chose
"sweep, then settle": the highlight runs across all five once when the tile
first paints and again whenever the committed regime CHANGES, then stays on the
committed regime. No commit (the service's unclear shell, or no payload) settles
on nothing, and all five stay dim.

The facts half (``regime_strip``, ``sweep``) is pure and tested on its own; the
tile half (``mount``, ``paint``) is the NiceGUI elements. The slabs are plain
elements with classes rather than an SVG, so the light can FADE between them:
each slab holds its dim and its lit face stacked, and the sweep crossfades the
lit face's opacity (a gradient itself cannot be transitioned).

Which regime is lit follows the COMMITTED regime even when ``unclear`` is set,
for the reason ``console_regime.regime_name`` states: ``unclear`` withholds a
weak sample's confidence, never a regime still in force.

The lit Trending slab wears its direction (by request, 2026-12-08): its own
green when the trend is up, and the theme's loss red with a falling line when
it is down. Its rising-line picture was the same in a selloff, so a down trend
read as an up one at a glance. A trend the service names no direction for
(``Trending · mixed``) is the theme's neutral with a flat line, also by
request: once the colour carries the direction, green would claim an up trend
the service refused to name.
"""
import colorsys

from nicegui import ui

from pages import regime_mix as _RM
from pages import ui_guard
from pages.fmt import num as _finite  # the ONE copy (pages/fmt.py)
from pages.options import theme as _theme
from shared import console_read as _cr

# The reference's order, left to right. It is not ``console_read.REGIME_ORDER``
# (which a test pins for the console's ranking), only the order this tile draws.
ORDER = ("mean_reversion", "choppy", "trending", "breakout", "crisis")

# Material icon names (Quasar's bundled set), each the reference's own picture:
# scales, a jagged wave, a rising line, a break out of a box, a falling line.
ICONS = {"mean_reversion": "balance", "choppy": "ssid_chart",
         "trending": "trending_up", "breakout": "open_in_new",
         "crisis": "trending_down"}

# A data-driven colour map: each regime has its own FIXED tone, so no class is
# ever built from a runtime value. The reference's colours: blue, silver,
# green, gold, copper. Each face is a top-to-bottom gradient, lighter above, so
# the slab reads as lit from overhead.
_LIT = {
    "mean_reversion": "from-[#6f9bff] via-[#2a5ce0] to-[#112f86]",
    "choppy": "from-[#f1f4f7] via-[#a9b0b9] to-[#575e67]",
    "trending": "from-[#8ff09a] via-[#35b83d] to-[#125a18]",
    "breakout": "from-[#ffe98a] via-[#e0ae18] to-[#7a5806]",
    "crisis": "from-[#ffbf8c] via-[#d06c2c] to-[#6e3010]",
}
_DIM = {
    "mean_reversion": "from-[#182746] via-[#0d182f] to-[#070e1f]",
    "choppy": "from-[#2c2f35] via-[#1c1e22] to-[#111215]",
    "trending": "from-[#163519] via-[#0c220f] to-[#061308]",
    "breakout": "from-[#372c12] via-[#221b08] to-[#140f03]",
    "crisis": "from-[#372012] via-[#221207] to-[#140a03]",
}
# The lit slab's glow. A drop-shadow FILTER, not a box-shadow: it follows the
# chamfered outline of an end slab, where a box-shadow would draw a rectangle.
_GLOW = {
    "mean_reversion": "drop-shadow-[0_0_14px_rgba(70,130,255,0.95)]",
    "choppy": "drop-shadow-[0_0_14px_rgba(225,232,240,0.8)]",
    "trending": "drop-shadow-[0_0_14px_rgba(80,230,95,0.95)]",
    "breakout": "drop-shadow-[0_0_14px_rgba(255,210,40,0.95)]",
    "crisis": "drop-shadow-[0_0_14px_rgba(255,140,60,0.95)]",
}
_SHADOW = "drop-shadow-[0_6px_6px_rgba(0,0,0,0.7)]"   # a dim slab on the floor

# The Trending slab's three tones. UP is the slab's own green. DOWN is the
# theme's ONE loss red (``theme.NEG_RGB``, audit UI-02) and MIXED its "flat /
# no signal" neutral (``theme.NEUTRAL_HEX``), so Settings -> Appearance moves
# them with every other red and grey. Both are tuned for TEXT (pale: lightness
# ~0.7), and a face drawn from the red itself read pink in the harness, so each
# face keeps its colour's hue and saturation and takes the green face's own
# three lightnesses (#8ff09a, #35b83d, #125a18: 0.75, 0.46, 0.21). Built once
# at import, so each tone is still a fixed class.
UP, DOWN, MIXED = "up", "down", "mixed"
_DOWN_ARROW = _RM.ARROW_DOWN
_FACE_LIGHTNESS = (0.75, 0.46, 0.21)


def _rgb(c):
    return f"rgb({c[0]},{c[1]},{c[2]})"


def _at_lightness(c, light):
    """``c`` with its hue and saturation kept and its HLS lightness set."""
    h, _l, s = colorsys.rgb_to_hls(*(v / 255 for v in c))
    return tuple(round(v * 255) for v in colorsys.hls_to_rgb(h, light, s))


def _tone_from(c, icon):
    """(lit face, glow, floor, icon) for a slab drawn in the colour ``c``."""
    c = tuple(c)
    rgba = f"{c[0]},{c[1]},{c[2]}"
    face = " ".join(f"{stop}-[{_rgb(_at_lightness(c, light))}]"
                    for stop, light in zip(("from", "via", "to"),
                                           _FACE_LIGHTNESS))
    return (face, f"drop-shadow-[0_0_14px_rgba({rgba},0.95)]",
            f"from-[rgba({rgba},0.55)]", icon)


_TRENDING_TONES = {
    DOWN: _tone_from(_theme.NEG_RGB, "trending_down"),
    MIXED: _tone_from(_theme.hex_rgb(_theme.NEUTRAL_HEX), "trending_flat"),
}


def _tones(key, tone):
    """(lit face, glow, floor, icon) for a slab. Only the Trending slab has a
    direction; every other slab, Breakout's Breakdown included, keeps its own."""
    if key == "trending" and tone in _TRENDING_TONES:
        return _TRENDING_TONES[tone]
    return _LIT[key], _GLOW[key], _FLOOR[key], ICONS[key]


# The lit slab's colour on the floor beneath it.
_FLOOR = {
    "mean_reversion": "from-[rgba(70,130,255,0.55)]",
    "choppy": "from-[rgba(225,232,240,0.4)]",
    "trending": "from-[rgba(80,230,95,0.55)]",
    "breakout": "from-[rgba(255,210,40,0.55)]",
    "crisis": "from-[rgba(255,140,60,0.55)]",
}
# The words: white on a lit slab, the regime's own colour, faded, on a dim one.
_TEXT_LIT = "text-white opacity-100 [text-shadow:0_1px_3px_rgba(0,0,0,0.75)]"
_TEXT_DIM = {
    "mean_reversion": "text-[#6f9be8] opacity-60",
    "choppy": "text-[#a7adb5] opacity-60",
    "trending": "text-[#6fd27a] opacity-60",
    "breakout": "text-[#e6c04a] opacity-60",
    "crisis": "text-[#e89a62] opacity-60",
}
# The lit slab stands proud of its neighbours, as in the reference.
_RAISE_LIT = "scale-[1.08] -translate-y-[3px] z-10"
_RAISE_DIM = "scale-100 translate-y-0 z-0"

# The outer two slabs are chamfered like the reference's ends; the middle three
# have square, slightly rounded corners. Percentages, so no ``calc``.
_SHAPE = {
    "mean_reversion": ("[clip-path:polygon(9%_0,100%_0,100%_100%,9%_100%,"
                       "0_80%,0_20%)]"),
    "crisis": "[clip-path:polygon(0_0,91%_0,100%_20%,100%_80%,91%_100%,0_100%)]",
}
_SHAPE_MID = "rounded-[3px]"

_ALL_SLAB = " ".join(sorted(
    {c for v in _GLOW.values() for c in v.split()} | set(_SHADOW.split())
    | {c for t in _TRENDING_TONES.values() for c in t[1].split()}
    | set(_RAISE_LIT.split()) | set(_RAISE_DIM.split())))
# The Trending slab's lit face and floor in every tone, removed before one is
# put back.
_TRENDING_FACES = " ".join(
    [_LIT["trending"]] + [t[0] for t in _TRENDING_TONES.values()])
_TRENDING_FLOORS = " ".join(
    [_FLOOR["trending"]] + [t[2] for t in _TRENDING_TONES.values()])
_ALL_TEXT = " ".join(sorted({c for v in _TEXT_DIM.values() for c in v.split()}
                            | set(_TEXT_LIT.split())))

_ROW = ("w-full flex-1 flex-nowrap items-stretch gap-[4px] px-[8px] "
        "pt-[24px] pb-[18px]")
# The slab and its stacked parts. ``transition-all`` on the slab carries the
# raise and the glow; the lit face and the floor fade on their own opacity.
_SLAB = ("relative flex-1 min-w-0 h-full transition-all duration-500 "
         "ease-out")
_BODY = "absolute inset-0 overflow-hidden"
_FACE = "absolute inset-0 bg-gradient-to-b"
_LIT_FACE = f"{_FACE} transition-opacity duration-500"
# Along the top face, a bright bevel and its hairline edge; down the middle, a
# soft sheen; along the bottom, the dark lip that is the slab's thickness; and
# its sides catch the light left and fall into shadow right.
_BEVEL = ("absolute inset-x-0 top-0 h-[9px] bg-gradient-to-b from-white/35 "
          "to-white/5")
_EDGE = "absolute inset-x-0 top-0 h-[1px] bg-white/55"
_SHEEN = ("absolute inset-x-0 top-[9px] h-[38%] bg-gradient-to-b from-white/15 "
          "to-transparent")
_LIP = ("absolute inset-x-0 bottom-0 h-[8px] bg-gradient-to-b from-black/30 "
        "to-black/65 border-t border-white/10")
_SIDES = ("absolute inset-0 shadow-[inset_2px_0_2px_rgba(255,255,255,0.18),"
          "inset_-2px_0_3px_rgba(0,0,0,0.5)]")
_FLOOR_BASE = ("absolute inset-x-[6%] top-full mt-[4px] h-[20px] "
               "bg-gradient-to-b to-transparent blur-[5px] "
               "transition-opacity duration-500 pointer-events-none")
# The picture on top, the words under it, all centred, so the words have the
# slab's whole width (by request, 2026-12-02: the reference put the picture
# beside the name, which left the words too small to read).
_WORDS = ("relative h-full items-center justify-center gap-[4px] "
          "px-[5px] pb-[9px] pt-[10px]")
_ICON = "text-[24px] leading-none transition-colors duration-500"
_NAME = ("text-[17px] leading-none font-bold tracking-[0.03em] uppercase "
         "text-center transition-colors duration-500")
_NOTE = ("text-[11px] leading-[1.15] font-semibold tracking-[0.03em] "
         "uppercase text-center transition-colors duration-500")

# One step of the sweep, in seconds. Five steps then the settle: about 1.8 s.
SWEEP_STEP_SEC = 0.3

NO_READING = "No reading yet."


def _tip(*parts):
    """A hover sentence from its parts, skipping the empty ones."""
    return " ".join(p.strip() if p.strip().endswith((".", "?", "!"))
                    else p.strip() + "." for p in parts if p and p.strip())


def display(regime_view):
    """The Market Regime word plus the reads that qualify it, for a
    ``cache:sentiment:regime`` payload.

    The ONE derivation of this dict, read by the Desk (as
    ``desk.regime_display``), by ``/sentiment``'s regime tile and by the Symbol
    page. It moved here from ``desk.py`` on 2026-12-10, when ``/sentiment``
    took this tile too and could not import the Desk.

    The word itself comes from ``console_read.regime_name`` — the SAME
    derivation the Market Regime Console prints, called rather than copied. A
    Desk that named a different regime than the page one click away would be
    worse than showing nothing.

    ``confidence`` is filtered through ``_finite``: a non-finite confidence must
    read as absent, not as a maximal one. That is the documented app-wide trap
    in its most expensive form — an all-NaN price read once scored 92.50 at
    confidence 1.0, a data outage rendering as a confident buy signal.

    ``tip`` is the word's hover sentence, off ``regime_mix.regime_picture`` — the
    same table the Market Regime Console hangs its own hovers from.

    ``word`` stays the service's word; ``arrow`` (▲ / ▼) and ``mixed`` are the
    mark drawn beside it, and ``line`` is the two together on one line.
    """
    r = regime_view if isinstance(regime_view, dict) else {}
    word = _cr.regime_name(r)
    return {
        "word": word,
        "arrow": _RM.regime_arrow(word),
        "mixed": _RM.regime_mixed(word),
        "line": _RM.regime_text(word),
        "tip": _RM.regime_picture(word),
        "committed_label": r.get("committed_label") or "",
        "confidence": _finite(r.get("confidence")),
        "direction": r.get("direction", 0),
        "direction_strong": bool(r.get("direction_strong")),
        "unclear": bool(r.get("unclear")),
    }


def regime_strip(reg):
    """``reg`` is ``display``'s dict. ``lit`` is the COMMITTED
    regime's key, or None with no commit; ``tip`` is the tile's hover;
    ``tone`` is DOWN for a downward trend (▼), MIXED for a trend with no named
    direction, else UP."""
    r = reg if isinstance(reg, dict) else {}
    key = r.get("committed_label")
    line = str(r.get("line") or r.get("word") or "").strip()
    word = r.get("word")
    if _RM.regime_arrow(word) == _DOWN_ARROW:
        tone = DOWN
    elif _RM.regime_mixed(word):
        tone = MIXED
    else:
        tone = UP
    return {"lit": key if key in ORDER else None,
            "tip": (_tip(line, str(r.get("tip") or "")) if line else "")
            or NO_READING,
            "tone": tone}


def sweep(lit):
    """The highlight's path: every slab in turn, then the committed one (or
    none). A list of keys and None, consumed one per ``SWEEP_STEP_SEC``."""
    return list(ORDER) + [lit if lit in ORDER else None]


def note(key):
    """What the tape does in a regime: the console's own gloss, in words."""
    return _cr.REGIME_NOTES.get(key, "")


def _slab(key):
    """One slab, dim. Returns its handles: the slab, its lit face, its floor
    reflection and its three words."""
    with ui.element("div").classes(f"{_SLAB} {_SHADOW} {_RAISE_DIM}") as slab:
        with ui.element("div").classes(
                f"{_BODY} {_SHAPE.get(key, _SHAPE_MID)}"):
            ui.element("div").classes(f"{_FACE} {_DIM[key]}")
            lit = ui.element("div").classes(f"{_LIT_FACE} {_LIT[key]} opacity-0")
            for part in (_SHEEN, _BEVEL, _EDGE, _LIP, _SIDES):
                ui.element("div").classes(part)
        floor = ui.element("div").classes(
            f"{_FLOOR_BASE} {_FLOOR[key]} opacity-0")
        with ui.column().classes(_WORDS):
            icon = ui.icon(ICONS[key]).classes(f"{_ICON} {_TEXT_DIM[key]}")
            name = ui.label(_cr.REGIME_LABELS[key]).classes(
                f"{_NAME} {_TEXT_DIM[key]}")
            gloss = ui.label(note(key)).classes(f"{_NOTE} {_TEXT_DIM[key]}")
    return slab, lit, floor, (icon, name, gloss)


def mount(tile_classes, title_classes, title, tip_props, on_click):
    """The tile, all five dim. Returns the handle ``paint`` updates."""
    with ui.column().classes(f"{tile_classes} overflow-hidden") as tile:
        ui.label(title).classes(title_classes)
        with ui.row().classes(_ROW):
            slabs = {key: _slab(key) for key in ORDER}
        tip = ui.tooltip(NO_READING).props(tip_props)
    tile.on("click", on_click)
    handle = {"slabs": slabs, "tip": tip, "lit": None, "shown": None,
              "queue": [], "painted": False, "tone": UP}

    @ui_guard.guard
    def _step():
        if not handle["queue"]:
            timer.deactivate()
            return
        _light(handle, handle["queue"].pop(0))

    timer = ui.timer(SWEEP_STEP_SEC, _step, active=False)
    handle["timer"] = timer
    return handle


def _light(handle, key):
    """Light one slab (or none) and dim the rest. Touches only the two slabs
    that change, so a repaint does not restart every transition."""
    if handle["shown"] == key:
        return
    for k in {handle["shown"], key} - {None}:
        _style(handle, k, k == key)
    handle["shown"] = key


def _style(handle, k, on):
    """One slab, lit or dim, in the handle's current tone."""
    slab, lit, floor, (icon, *words) = handle["slabs"][k]
    face, glow, glow_floor, picture = _tones(k, handle.get("tone", UP))
    slab.classes(remove=_ALL_SLAB,
                 add=f"{glow if on else _SHADOW} "
                     f"{_RAISE_LIT if on else _RAISE_DIM}")
    if k == "trending":
        # Only this slab changes colour; the others keep their one face.
        lit.classes(remove=_TRENDING_FACES, add=face)
        floor.classes(remove=_TRENDING_FLOORS, add=glow_floor)
    for layer in (lit, floor):
        layer.classes(remove="opacity-0 opacity-100",
                      add="opacity-100" if on else "opacity-0")
    # A dim slab wears its own picture; only a lit down trend's line falls.
    icon.name = picture if on else ICONS[k]
    for w in (icon, *words):
        w.classes(remove=_ALL_TEXT,
                  add=_TEXT_LIT if on else _TEXT_DIM[k])


def paint(handle, facts):
    """Repaint from ``regime_strip``'s facts. A first paint, or a changed
    commit, runs the sweep; a turn in the trend's direction recolours the lit
    slab in place; any other repaint changes only the hover."""
    handle["tip"].text = facts["tip"]
    lit = facts["lit"]
    tone = facts.get("tone", UP)
    turned = tone != handle.get("tone", UP)
    handle["tone"] = tone
    if handle["painted"] and lit == handle["lit"]:
        if turned and handle["shown"] is not None:
            _style(handle, handle["shown"], True)
        return
    handle["painted"] = True
    handle["lit"] = lit
    handle["queue"] = sweep(lit)
    handle["timer"].activate()
