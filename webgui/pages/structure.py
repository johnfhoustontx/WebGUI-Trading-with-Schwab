"""The dealer-structure bar's geometry — where spot and the gamma flip sit
between the put wall and the call wall, as percentages along the bar.

Shared by the Desk (``/desk``) and the Symbol Dossier. It lived in
``pages/desk.py`` until a second page needed it; a page reaching into another
PAGE module for its arithmetic is the wrong shape, and this follows the
``pages/scorecard.py`` precedent (moved out of a page module on 2026-09-12
for the same reason). ``desk`` re-exports ``structure_positions``,
so ``desk.structure_positions`` still resolves for its existing tests.

Everything here is PURE (no bus reads, never raises) except ``structure_map``,
the one widget builder: it draws the bar the geometry describes. It lives
beside that geometry rather than in either page so the Desk and the Dossier
cannot draw the same span two ways. The wall-trust rule (``walls_trustworthy``),
the flip read (``flip_read``) and the regime word (``regime_word``) moved here
from ``pages/desk.py`` for the same reason; ``desk`` re-exports each by name.
"""
from nicegui import ui

from pages.console import left_class as _left_class
from pages.fmt import num as _finite  # the ONE copy (pages/fmt.py)


def structure_positions(spot, flip, put_wall, call_wall):
    """Percentage positions along the structure bar, or None if undrawable.

    Returns ``{"put_wall": 0.0, "call_wall": 100.0, "spot": pct, "flip": pct|None}``
    with the walls pinned to the ends, since the bar's whole job is to show where
    price sits BETWEEN them.

    Percentages, not a viewBox: the caller applies them as ``left-[{pct}%]``
    Tailwind arbitrary values. Drawing this as a scaled SVG would need
    ``vector-effect: non-scaling-stroke`` to stop the non-uniform scale smearing
    the strokes, and DOMPurify strips that attribute — leaving strokes thick
    horizontally and hairline vertically while the server-side string stays
    perfectly correct, which is invisible to every test. Never raises.
    """
    lo, hi = _finite(put_wall), _finite(call_wall)
    s = _finite(spot)
    # No walls, no bar — and a non-finite spot is withheld rather than clamped,
    # because the clamp would place it exactly ON a wall (see ``_finite``).
    if lo is None or hi is None or s is None or hi <= lo:
        return None
    span = hi - lo

    def _pct(v):
        f = _finite(v)
        if f is None:
            return None
        return round(min(100.0, max(0.0, (f - lo) / span * 100.0)), 2)

    # The flip is optional decoration on a bar the walls already define, so a
    # missing (or non-finite) flip costs the tick, not the whole bar.
    return {"put_wall": 0.0, "call_wall": 100.0, "spot": _pct(s),
            "flip": _pct(flip)}


# ── the regime word ──────────────────────────────────────────────────────────
# ONE regime word, ONE source. ``gex_regime`` (spot vs the flip) is the only
# input; ``net_gex`` is displayed as a magnitude beside it and must never reach
# this map. The two can legitimately disagree — a symbol can sit above its flip
# while net GEX prints negative — and a row that made two conflicting regime
# claims would be the /sentiment/sectors-vs-/sentiment/rotation bug reproduced
# inside a single line of text.
REGIME_WORDS = {"above": "LONG GAMMA · PINS", "below": "SHORT GAMMA · RUNS",
                "na": "—"}
NO_REGIME = "—"


def regime_word(gex_regime):
    """The dealer-regime headline for a matrix row's ``gex_regime``."""
    return REGIME_WORDS.get(gex_regime, NO_REGIME)


# ── wall trust and the flip read ─────────────────────────────────────────────
def walls_trustworthy(net_gex, stale):
    """Whether this row's call/put walls may be shown at all.

    Two ways they cannot be. **Stale**: the collector has stopped, so the walls
    describe some earlier tape. **net GEX present-but-exactly-zero**: index
    option open interest reads 0 after hours, which yields an all-zero GEX grid,
    and the wall picked out of an all-zero grid is an artefact of the argmax tie-
    break — an arbitrary strike wearing the authority of a level. Absent net GEX
    is NOT that signature (the symbol simply doesn't publish the figure), so it
    keeps its walls.
    """
    if stale:
        return False
    return not (net_gex is not None and net_gex == 0.0)


def flip_read(spot, flip):
    """``(side, distance_pct)`` — which side of the flip spot sits on, and how far.

    The distance is a MAGNITUDE in percent of the flip level (so $SPX and SPY are
    comparable at a glance); the side carries the sign. ``(None, None)`` whenever
    either input is missing or non-finite — a flip side is a claim about dealer
    hedging, and there is no honest one to make without both numbers.
    """
    if spot is None or flip is None or flip == 0:
        return None, None
    return ("above" if spot >= flip else "below",
            round(abs(spot - flip) / abs(flip) * 100.0, 4))


# ── the drawn bar ────────────────────────────────────────────────────────────
# The wall/flip/spot palette. Fixed constants, so the class set stays finite.
CALL_HEX = "#2dd4a7"                   # the call wall, and its marker on the map
PUT_HEX = "#fb5f7c"                    # the put wall, and its marker
FLIP_HEX = "#f5b841"                   # the gamma flip tick
SPOT_HEX = "#22d3ee"                   # the spot dot
# The depth of the bar (the recessed channel, 2026-12-28). None of these is a
# colour of the page's own: the groove and the posts' edges are black and white
# at an alpha, so they sit on whatever the card's colour is, and the posts and
# the bead take the four palette constants above.
_GROOVE = ("absolute left-0 right-0 top-[10px] h-[14px] rounded-full "
           "pointer-events-none")
# A post's lit left edge, its dark right edge, and the shadow it throws.
_POST_BEVEL = ("inset_1px_0_0_rgba(255,255,255,0.55),"
               "inset_-2px_0_0_rgba(0,0,0,0.35),"
               "2px_2px_3px_rgba(0,0,0,0.6)")


def structure_map(pos):
    """The put-wall → call-wall span with spot and the gamma flip marked on it.

    This is a CELL of the dealer row (the flexible 4th track), not a tier of its
    own: the whole reading is "where does price sit between the walls", which is
    only legible beside the symbol and the two wall prices it refers to.

    Drawn with depth: a groove cut into the row, the two walls as raised posts
    at its ends, and spot as a bead resting in it. The depth is drawing only;
    it carries no reading the flat bar did not.

    Positioned divs at ``left-[{pct}%]``, NOT a scaled ``viewBox`` SVG: that
    would need ``vector-effect: non-scaling-stroke`` to stop the non-uniform
    scale smearing the strokes, and NiceGUI's bundled DOMPurify strips that
    attribute — the strokes render thick horizontally and hairline vertically
    while the server-side string stays perfectly correct, so no test can see it.
    This repo has been bitten by that twice.

    The percentages are a genuinely continuous computed position, which is the
    documented exception to the map-to-a-finite-palette rule; every COLOUR below
    is a fixed palette constant.
    """
    with ui.element("div").classes("relative h-[34px] w-full"):
        # ── the groove, and it is NOT decoration ─────────────────────────────
        # It is what connects the put wall to the call wall: without it the map
        # is four floating markers over empty space rather than one span with
        # price somewhere along it, which is the entire reading this cell
        # exists to give. The FIRST two children, because painting order is
        # what puts them BEHIND the markers.
        #
        # 1. The groove itself: dark at the top and lighter at the bottom, with
        #    a shadow under its upper lip and a thin light line under its lower
        #    one, which is what makes it read as cut INTO the row.
        ui.element("div").classes(
            f"{_GROOVE} bg-gradient-to-b from-black/70 to-white/[0.07] "
            "shadow-[inset_0_2px_3px_rgba(0,0,0,0.8),"
            "0_1px_0_rgba(255,255,255,0.08)]")
        # 2. The tint lying in it: rose at the put end, clear in the middle,
        #    green at the call end, so the DIRECTION of the span is legible
        #    before any number is read. Both stops carry the wall hexes;
        #    written as `rgba()` with NO SPACES, because a Tailwind arbitrary
        #    value cannot contain one (underscore is the escape).
        ui.element("div").classes(
            f"{_GROOVE} bg-gradient-to-r from-[rgba(251,95,124,0.38)] "
            "via-transparent to-[rgba(45,212,167,0.38)]")
        # The flip before the posts and the bead, so the bead rides over it
        # when price sits on the flip.
        if pos.get("flip") is not None:
            ui.element("div").classes(
                f"absolute top-[7px] h-[20px] w-px bg-[{FLIP_HEX}] "
                f"opacity-[.85] {_left_class(pos['flip'])}")
            # Named, because a lone amber hairline between two walls is not
            # self-explanatory. `ml-[-7px]` half-centres it on the tick.
            ui.label("FLIP").classes(
                f"absolute bottom-[-5px] ml-[-7px] text-[10px] "
                f"text-[#4b6070] {_left_class(pos['flip'])}")
        # The walls: two raised posts standing taller than the groove. They are
        # the span's ends, the only part of it that is a fixed fact.
        ui.element("div").classes(
            f"absolute top-[3px] h-[28px] w-[6px] rounded-[2px] "
            f"bg-[{PUT_HEX}] shadow-[{_POST_BEVEL}] "
            f"{_left_class(pos['put_wall'])}")
        # The call wall sits at 100%, so without pulling it back by its own
        # width it would hang past the map and widen the whole panel —
        # enough to make the row report a horizontal overflow.
        ui.element("div").classes(
            f"absolute top-[3px] h-[28px] w-[6px] ml-[-6px] rounded-[2px] "
            f"bg-[{CALL_HEX}] shadow-[{_POST_BEVEL}] "
            f"{_left_class(pos['call_wall'])}")
        if pos.get("spot") is not None:
            # A bead, not a third post: lit from the upper left, with a shadow
            # under it and a little of its own light around it. `ml-[-8px]`
            # centres its 16px on the percentage (a negative margin, so
            # nothing overflows to the right).
            ui.element("div").classes(
                f"absolute top-[9px] w-[16px] h-[16px] ml-[-8px] rounded-full "
                f"bg-[radial-gradient(circle_at_35%_30%,white_0%,"
                f"{SPOT_HEX}_40%,rgb(7,72,92)_100%)] "
                f"shadow-[0_3px_3px_rgba(0,0,0,0.65),"
                f"0_0_9px_rgba(34,211,238,0.5)] "
                f"{_left_class(pos['spot'])}")
