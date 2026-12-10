"""The five regime slabs' look and the one rule for the Trending slab's tone.

Pure: ``colorsys`` and nothing else, pinned by
``webgui/tests/test_gauges_tier1.py``. Two renderers draw these slabs:
``webgui/pages/regime_strip.py`` (the Desk and ``/sentiment``, Tailwind classes
built from these values once at import) and
``services/options_svc/market_console.py`` (the pushed Market Snapshot image,
plain CSS). Both read the colours here, so the picture on the phone and the
tile on the page cannot drift apart. Moved out of ``regime_strip`` on
2026-12-10, when the image took the slabs too.

The look is the operator's reference (2026-12-02): blue, silver, green, gold,
copper, each face a top-to-bottom gradient, lighter above, so the slab reads as
lit from overhead.
"""
import colorsys

# The reference's order, left to right. It is not ``console_read.REGIME_ORDER``
# (which a test pins for the console's ranking), only the order the tile draws.
ORDER = ("mean_reversion", "choppy", "trending", "breakout", "crisis")

# Material icon names, each the reference's own picture: scales, a jagged wave,
# a rising line, a break out of a box, a falling line.
ICONS = {"mean_reversion": "balance", "choppy": "ssid_chart",
         "trending": "trending_up", "breakout": "open_in_new",
         "crisis": "trending_down"}

# Each face as (top, middle, bottom).
LIT = {
    "mean_reversion": ("#6f9bff", "#2a5ce0", "#112f86"),
    "choppy": ("#f1f4f7", "#a9b0b9", "#575e67"),
    "trending": ("#8ff09a", "#35b83d", "#125a18"),
    "breakout": ("#ffe98a", "#e0ae18", "#7a5806"),
    "crisis": ("#ffbf8c", "#d06c2c", "#6e3010"),
}
DIM = {
    "mean_reversion": ("#182746", "#0d182f", "#070e1f"),
    "choppy": ("#2c2f35", "#1c1e22", "#111215"),
    "trending": ("#163519", "#0c220f", "#061308"),
    "breakout": ("#372c12", "#221b08", "#140f03"),
    "crisis": ("#372012", "#221207", "#140a03"),
}
# The lit slab's glow and its colour on the floor beneath it: (r, g, b, alpha).
GLOW = {
    "mean_reversion": (70, 130, 255, 0.95),
    "choppy": (225, 232, 240, 0.8),
    "trending": (80, 230, 95, 0.95),
    "breakout": (255, 210, 40, 0.95),
    "crisis": (255, 140, 60, 0.95),
}
FLOOR = {
    "mean_reversion": (70, 130, 255, 0.55),
    "choppy": (225, 232, 240, 0.4),
    "trending": (80, 230, 95, 0.55),
    "breakout": (255, 210, 40, 0.55),
    "crisis": (255, 140, 60, 0.55),
}
GLOW_PX = 14
# The words on a dim slab: the regime's own colour, faded to this opacity.
TEXT_DIM = {
    "mean_reversion": "#6f9be8",
    "choppy": "#a7adb5",
    "trending": "#6fd27a",
    "breakout": "#e6c04a",
    "crisis": "#e89a62",
}
TEXT_DIM_OPACITY = 0.6
# The outer two slabs are chamfered like the reference's ends, as CSS
# ``polygon()`` points; the middle three are plain rectangles.
CHAMFER = {
    "mean_reversion": "9% 0,100% 0,100% 100%,9% 100%,0 80%,0 20%",
    "crisis": "0 0,91% 0,100% 20%,100% 80%,91% 100%,0 100%",
}

# The Trending slab's three tones. UP is the slab's own green. DOWN and MIXED
# are each renderer's loss red and "flat / no signal" neutral, passed in: both
# are tuned for TEXT (pale), and a face drawn from the colour itself read pink,
# so each face keeps the colour's hue and saturation and takes the green face's
# own three lightnesses (#8ff09a, #35b83d, #125a18).
UP, DOWN, MIXED = "up", "down", "mixed"
FACE_LIGHTNESS = (0.75, 0.46, 0.21)
TONE_ICONS = {DOWN: "trending_down", MIXED: "trending_flat"}

# The direction words. ▲ / ▼ beside a word, "mixed" beside a bare Trending.
ARROW_UP, ARROW_DOWN = "▲", "▼"
REGIME_ARROWS = {"Rallying": "▲", "Firming": "▲",
                 "Retreating": "▼", "Softening": "▼"}
MIXED_WORD = "Trending"


def regime_arrow(word):
    """▲ / ▼ for a direction word, or "" for anything else."""
    return REGIME_ARROWS.get(str(word or "").strip(), "")


def regime_mixed(word):
    """True for the trending word printed WITHOUT a direction."""
    return str(word or "").strip() == MIXED_WORD


def tone(word):
    """The lit Trending slab's tone for the displayed regime word: DOWN for a
    downward trend (▼), MIXED for a trend with no named direction, else UP."""
    if regime_arrow(word) == ARROW_DOWN:
        return DOWN
    if regime_mixed(word):
        return MIXED
    return UP


def lit_key(committed_label):
    """The slab to light: the service's COMMITTED regime, or None."""
    return committed_label if committed_label in ORDER else None


def at_lightness(rgb, light):
    """``rgb`` with its hue and saturation kept and its HLS lightness set."""
    h, _l, s = colorsys.rgb_to_hls(*(v / 255 for v in rgb))
    return tuple(round(v * 255) for v in colorsys.hls_to_rgb(h, light, s))


def tone_face(rgb):
    """(top, middle, bottom) face colours as ``(r, g, b)`` for a slab drawn
    in ``rgb`` at the green face's lightnesses."""
    return tuple(at_lightness(tuple(rgb), light) for light in FACE_LIGHTNESS)
