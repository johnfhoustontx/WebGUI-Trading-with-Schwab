"""Gamma page — GEX / Charm / DEX / Vanna exposure + intraday heatmap.

Tier-3 reader: this page holds **no engine call**. The live option-chain fetch +
GammaEngine compute (GEX/Charm/DEX/Vanna) + per-view summary/walls/history grids +
term grid + the Explain document + the Analyze prompt all live in the options
service compute module and are published to the Redis bus by the service
(``cache:options:gamma`` + ``cache:options:gamma_explain`` + ``cache:options:gamma_analyze``).
This page **reads** those cached snapshots and renders them, and drives refresh/
explain/analyze by **enqueuing commands** (``gamma_refresh``/``gamma_explain``/
``gamma_analyze``). The figure/transform builders below stay pure + unit-tested.

JSON-key gotcha (load-bearing): the per-strike ``data`` dicts (gex/charm/dex/vanna,
keyed by ``strike_float``) and the history rows' grid dict (tuple index 6) have
FLOAT keys. Redis stores the snapshot as JSON, so those float keys round-trip to
STRINGS. The pure builders (``bars_from_gex`` sorts + numeric-compares strikes;
``heatmap_matrix`` sorts strikes) require float keys — so the page re-floats them
via ``_refloat_keys`` BEFORE feeding the builders. The builders stay unchanged.
"""
import screen_names
import datetime as _dt
import itertools
import json
import logging
import math
from zoneinfo import ZoneInfo

import app_settings
import page_help as _page_help
import visitor_limit
from pages import busy as _busy
from pages import copy as _copy  # the ONE copy (pages/copy.py)
from pages import fmt as _fmt    # the ONE numeric vocabulary (pages/fmt.py)
from pages import ui_kit as kit
from pages.ui_guard import guard, guard_async
from shared import market_calendar as _mc
from shared import gamma_heat_config as _heat_cfg  # Tier-1 allow-listed: config
from shared import public_gamma as _pg  # Tier-1 allow-listed: config + validator
from shared import symbols as _symbols
from . import flow_panels as _fx
from . import gamma_futures as _gf
from . import gamma_oi as _oi
from . import gamma_heat as _heat
from . import gamma_ridge as _ridge
from . import gamma_timing as _timing
from . import gamma_well as _well
from . import gamma_shared_fig as _gfig  # one heatmap per process (IO-02)
from .inputs import select_all_on_focus
from . import theme as _theme
from .theme import FLOW_KEYFRAMES_CSS, MUTED

# The exposure field runs in the CALL colour for call-heavy (positive net) and the
# PUT colour for put-heavy (negative): purple and maroon since 2026-10-28, cyan and
# magenta before (docs/plans/2026-08-15-gamma-plasma-palette-design.md). These two
# are the ramp's end stops, and they do double duty — the by-strike bars and the
# sided wall lines use them, so a bar, a wall and the cells around them all read
# as the same instrument.
#
# Since 2026-10-11 the operator chooses them: ``config/theme.toml [gamma]``, in
# Settings → Appearance. ``palette`` is everything the page derives from those
# four colours, and the constants below are its output for the running theme,
# resolved once at import like the rest of the theme (a web GUI restart applies
# a change).


def palette(colours):
    """Every colour the page draws in "the call colour" or "the put colour",
    from the four an operator can choose (``theme.gamma_colors``). PURE.

    The contour lines are a pale tint of each main colour and the ridge plot's
    fills a dark one, so both follow a chosen colour instead of staying cyan
    and magenta beside it.

    The by-strike BARS wear each side's MAIN colour (``bar_pos`` / ``bar_neg``;
    the user's choice, 2026-11-14, on every tab; the low colour from 2026-10-28
    until then), as do the walls, the hedge panel, the well and the ridge. The
    two keys stay apart from ``pos`` / ``neg`` so the bars can be moved again
    in this one place."""
    call, put = colours["call"], colours["put"]
    return {
        "pos": call, "neg": put,
        "bar_pos": call, "bar_neg": put,
        "stops": _heat.ramp_stops(colours),
        "contour_above": _heat.rgba(_heat.tint(call, 0.78), 0.62),
        "contour_below": _heat.rgba(_heat.tint(put, 0.78), 0.62),
        "well_valley": _heat.rgba(call, 0.26),
        "well_hill": _heat.rgba(put, 0.26),
        "ridge_above": _heat.rgba(_heat.shade(call, 0.4), 0.9),
        "ridge_below": _heat.rgba(_heat.shade(put, 0.4), 0.9),
        "wash": _wash_stops(colours),
    }


# The wash behind the heat map (``_wash_background``): call side at the top,
# put side at the bottom, each a dark tint of that side's LOW colour over a
# near-black ground. (Until 2026-10-28 the shipped plasma lows kept the plasma
# design's own four tones; those lows are no longer shipped.)
_WASH_GROUND = "#0e1016"     # nearly neutral: a navy ground would tint every wash blue
_WASH_MIX = ((0.00, "call_low", 0.25), (0.46, "call_low", 0.20),
             (0.62, "put_low", 0.20), (1.00, "put_low", 0.24))


def _wash_stops(colours):
    return [[pos, _heat.mix(_WASH_GROUND, colours[key], weight)]
            for pos, key, weight in _WASH_MIX]


_PAL = palette(_theme.gamma_colors(_theme.THEME))
POS_COLOR = _PAL["pos"]
NEG_COLOR = _PAL["neg"]
BAR_POS_COLOR = _PAL["bar_pos"]     # the by-strike bars: each side's main colour
BAR_NEG_COLOR = _PAL["bar_neg"]
CALL_WALL_COLOR = POS_COLOR
PUT_WALL_COLOR = NEG_COLOR
SPOT_COLOR = "#ffd54f"
PRICE_LINE = "#f5f5f5"          # off-white — spot track overlaid on the dark heatmap
# Level lines that are NOT call/put-sided need colors from OUTSIDE the ramp, or they
# read as data. Lavender (which the walls vacated when they went sided) and amber
# are the two the plasma ramp never reaches — pinned by a test.
FLIP_COLOR = "#b39ddb"
PROJ_FLIP_COLOR = "#ffb74d"   # projected EOD delta-flip (0-DTE charm drift)
# A strike whose calls and puts nearly cancel (gamma_heat.balanced_marks). A cool
# grey: amber is the projected flip's, lavender the flip's, and both ramp colours
# are the walls'. A test pins it distinct from every other level's colour.
BALANCED_COLOR = "#9fb3c8"
# Contour lines over the heatmap: a pale tint of each ramp end, part see-through,
# so a line reads against its own colour without hiding the cells under it.
CONTOUR_ABOVE_COLOR = _PAL["contour_above"]
CONTOUR_BELOW_COLOR = _PAL["contour_below"]
# The gravity well's ground: each ramp end, mostly see-through, under its line.
WELL_VALLEY_FILL = _PAL["well_valley"]
WELL_HILL_FILL = _PAL["well_hill"]
# Numbers each build of a contour series (see ``heatmap_figure``).
_CONTOUR_BUILD = itertools.count(1)
WELL_HEIGHT = 250
# The ridge plot's fills: a dark tint of each ramp end, nearly opaque, so a ridge
# hides the part of the one behind it that it stands in front of.
RIDGE_ABOVE_FILL = _PAL["ridge_above"]
RIDGE_BELOW_FILL = _PAL["ridge_below"]
RIDGE_HEIGHT = 440
# The chart's top is this many typical peaks above the top row. A peak taller
# than that runs off the top; without the limit one outlier would squeeze
# every row into the bottom of the panel to fit itself.
RIDGE_HEADROOM = 2.0
PANEL_BORDER = "rgba(120,140,160,0.16)"   # hairline framing the washed plot area

# Dark theme for all charts (matches the app's dark shell).
DARK_BG = "#1b1b1b"
GRID = "#333333"
FONT = "#e6e6e6"

# Friendlier toggle/title labels: GEX→GAMMA, DEX→DELTA (internal view keys + the
# engine/cache strings stay "GEX"/"DEX" — only the display label changes).
_VIEW_LABELS = {"GEX": "Gamma", "DEX": "Delta", "Net Prem": "Net Premium"}
# Title case like Charm and Vanna beside them, and the word whole (audit
# UI-14/15). The ``?tab=`` slugs predate these labels and are addresses people
# hold, so they stay what they were (``tab_slug``).
_TAB_SLUGS = {"GEX": "gamma", "DEX": "delta", "Net Prem": "net-prem"}

# Shared plot-area margins for the "by strike" bars + the intraday heatmap. Both
# panels use the SAME top/bottom margins so their Strike axes occupy the identical
# vertical pixel band — a given strike lines up across both panels (and the
# shared-strike crosshair lands on the right row in each). The bottom margin fits
# the heatmap's rotated time labels; the bars just leave that space empty.
_PLOT_MARGIN_TOP = 48
_PLOT_MARGIN_BOTTOM = 64

# Diverging PLASMA color-axis stops. The axis is symmetric about zero (0.0 = most
# negative … 0.50 = zero … 1.0 = most positive) while the reference design's ramps
# are one-sided intensity ramps, so each ramp is MIRRORED outward from the centre:
# put-heavy runs aubergine → magenta → pale pink, call-heavy runs deep blue → cyan
# → ice. Net ≈ 0 stays TRANSPARENT so the wash behind shows through (rgba alpha is
# honored by the interpolated heatmap image) — that is what lets the panel read as
# depth rather than a box.
#
# Two properties here are deliberate, not incidental:
#  • the ALPHA ramp (0 at the centre → ~1 at the extremes) is what blends the field
#    into the page, and the design does the same (`0.10 + a^1.05 * 0.90`);
#  • the MAIN colour is reached at 0.88/0.12 rather than at the ends, so the
#    largest values share it and the rest grade toward the low colour. That
#    reproduces the design's `pow(a, 1.7)` colour-position shaping without needing a
#    non-linear axis.
# Shared by all four intraday views via ``_coloraxis``.
#
# The positions and opacities are ``gamma_heat.RAMP``; the four colours are
# the operator's (``[gamma]``), shipped as maroon and its low colour, clear at
# zero, then purple's low colour and purple.
HEAT_STOPS = _PAL["stops"]

# The washed plot background, blue at the top fading to magenta at the bottom.
#
# This sets ``plotBackgroundColor``, which commit e6ef342 removed — read that
# before "fixing" it back. There it held a FLAT grey (the old ``HEATMAP_SEP``)
# which showed through the gaps between individually-bordered cells and read as a
# separator mesh. The same commit turned on ``interpolation: True``, which renders
# the heatmap as ONE continuous image with no cell gaps at all — so nothing can
# show BETWEEN cells any more, and a gradient here is a wash painted behind that
# image, not a mesh. Its job is to keep quiet strikes reading as dim colour instead
# of empty space.
def _wash_background():
    return {
        "linearGradient": {"x1": 0, "y1": 0, "x2": 0, "y2": 1},
        "stops": [list(stop) for stop in _PAL["wash"]],
    }


def _apply_wash(fig):
    """Paint the plasma wash behind a heatmap's plot area and frame it."""
    fig["chart"]["plotBackgroundColor"] = _wash_background()
    fig["chart"]["plotBorderWidth"] = 1
    fig["chart"]["plotBorderColor"] = PANEL_BORDER
    return fig


def _dark_axis(title=None):
    """Shared dark-theme axis options (grid/line/label colors + optional title)."""
    ax = {"gridLineColor": GRID, "lineColor": "#555555",
          "labels": {"style": {"color": FONT}}}
    if title is not None:
        ax["title"] = {"text": title, "style": {"color": FONT}}
    return ax


def _base_chart(chart_type, height):
    """Common Highcharts scaffolding (dark bg, no credits/a11y/legend)."""
    return {
        "chart": {"type": chart_type, "backgroundColor": DARK_BG, "height": height,
                  "spacingTop": 8, "style": {"fontFamily": "inherit"}},
        "credits": {"enabled": False},
        "accessibility": {"enabled": False},
        "legend": {"enabled": False},
    }


def _strike_plotline(value, color, dash, text):
    """A reference plotLine across the strike axis, labeled at its right edge."""
    return {"value": value, "color": color, "width": 2, "dashStyle": dash, "zIndex": 5,
            "label": {"text": text, "align": "right", "x": -4,
                      "style": {"color": color, "fontSize": "10px"}}}


def _strike_step(strikes):
    """Row height for a linear strike axis = the MEDIAN positive gap between
    consecutive strikes (so heatmap cells tile to FILL the panel).

    Using the median, not the minimum: a chain that mixes spacings — e.g. 1.0
    strikes near the money among 2.5 strikes elsewhere (QCOM, SPCX, …) — would,
    under the minimum, get 1.0-tall rows separated by ~1.5 of dead space (thin,
    uneven rows). The median row height tiles the majority spacing densely (like
    $SPX's uniform grid); the few finer strikes just overlap slightly. Falls back
    to 1.0 when there are no gaps."""
    import statistics
    diffs = [b - a for a, b in zip(strikes, strikes[1:]) if b > a]
    return statistics.median(diffs) if diffs else 1.0


# A resampled ladder past this many rows is refused — the raster gains nothing
# beyond the panel's own pixel height (~570px), and a pathological chain (one
# stray half-strike among round ones) would otherwise explode the row count.
_MAX_UNIFORM_ROWS = 240


def uniform_strike_grid(strikes, z):
    """Resample ``(strikes, z)`` onto an EVENLY spaced strike ladder.

    ``interpolation: True`` rasterizes the heatmap onto a canvas laid out on ONE
    uniform row height (``_strike_step``, the median gap). That is fine for a chain
    whose strikes are evenly spaced — every symbol here except **$NDX**, which
    quotes 5-wide near the money among 10-wide elsewhere (measured live: 28 gaps of
    5 among 56 of 10). Under a 10-row canvas the 5-wide strikes collide two-into-one
    and the cells between them are never written, so the upscaled image reads as a
    comb of vertical stripes instead of a smooth field.

    Filling the ladder to the FINEST gap makes the data grid match the canvas grid.
    The inserted rows are linearly interpolated between their bracketing real
    strikes — which invents no information the chart wasn't already implying, since
    an interpolated heatmap shades between samples regardless; it just does the
    shading on a grid the rasterizer can represent. A column is left ``None``
    wherever either bracketing strike is ``None``, so genuine holes stay holes.

    Returns ``(strikes, z)`` UNCHANGED when the ladder is already uniform (the
    common case — no cost), when there is nothing to resample, or when the result
    would exceed ``_MAX_UNIFORM_ROWS``."""
    if len(strikes) < 3:
        return strikes, z
    gaps = [b - a for a, b in zip(strikes, strikes[1:]) if b > a]
    if not gaps:
        return strikes, z
    step = min(gaps)
    # Uniform already? (fp tolerance — strikes arrive as floats off JSON.)
    if max(gaps) - step <= step * 1e-6:
        return strikes, z
    span = strikes[-1] - strikes[0]
    n = int(round(span / step)) + 1
    if n > _MAX_UNIFORM_ROWS or n <= len(strikes):
        return strikes, z
    ncols = len(z[0]) if z else 0
    ladder = [strikes[0] + i * step for i in range(n)]
    tol = step * 1e-6
    out = []
    j = 0                        # index of the real strike at/below the ladder row
    for y in ladder:
        while j + 1 < len(strikes) and strikes[j + 1] <= y + tol:
            j += 1
        if abs(strikes[j] - y) <= tol:          # a real strike — take its row as-is
            out.append(list(z[j]))
            continue
        if j + 1 >= len(strikes):               # past the last real strike
            out.append([None] * ncols)
            continue
        lo, hi = strikes[j], strikes[j + 1]
        w = (y - lo) / (hi - lo) if hi > lo else 0.0
        a_row, b_row = z[j], z[j + 1]
        out.append([None if (a is None or b is None) else a + (b - a) * w
                    for a, b in zip(a_row, b_row)])
    return ladder, out


def _view_label(view):
    """Display label for a view (GEX→Gamma, DEX→Delta, Net Prem→Net Premium)."""
    return _VIEW_LABELS.get(view, view)


def _darker(hexc, factor=0.55):
    """Return a darker shade of a ``#rrggbb`` color (for the beveled bar border)."""
    h = hexc.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return "#%02x%02x%02x" % (int(r * factor), int(g * factor), int(b * factor))


def _composite(hexc, overlay, alpha):
    """Flatten an ``rgba(overlay, overlay, overlay, alpha)`` layer over an opaque base.

    ``overlay`` is a single channel value (255 = white, 0 = black), since the
    design's bevel is a pure white→black wash. Returns an opaque ``#rrggbb``."""
    h = hexc.lstrip("#")
    base = [int(h[i:i + 2], 16) for i in (0, 2, 4)]
    return "#%02x%02x%02x" % tuple(
        max(0, min(255, round(c * (1 - alpha) + overlay * alpha))) for c in base)


# The reference design's glass bevel, as (position, overlay-channel, alpha):
#   linear-gradient(180deg, rgba(255,255,255,.85) 0%, rgba(255,255,255,.28) 22%,
#                   rgba(255,255,255,.04) 46%, rgba(0,0,0,.30) 74%, rgba(0,0,0,.55) 100%)
# laid over the bar's own colour — a bright specular top rolling to a dark
# underside, which is the whole of the "3D" read.
BEVEL_STOPS = [(0.00, 255, 0.85), (0.22, 255, 0.28), (0.46, 255, 0.04),
               (0.74, 0, 0.30), (1.00, 0, 0.55)]

# Design: box-shadow 0 0 12px <bar colour>. Highcharts' shadow `width` is the blur.
GLOW_WIDTH = 12


def bevel_stops(hexc):
    """``[[position, colour], …]``: the glass bevel baked over ``hexc``, light
    edge first. An SVG fill takes one paint, so the wash is in the stops."""
    return [[pos, _composite(hexc, ov, a)] for pos, ov, a in BEVEL_STOPS]


def bevel_fill(hexc, mirrored=False):
    """The design's glass bevel as a Highcharts gradient fill over ``hexc``.

    An SVG fill takes ONE paint, so the design's CSS overlay-on-top-of-a-colour is
    BAKED into the stops via ``_composite`` rather than layered. Highcharts leaves
    ``gradientUnits`` unset for 0–1 coordinates, so the gradient is
    ``objectBoundingBox`` — each bar gets the bevel scaled to its own box, which is
    what makes a short bar look like a short cylinder rather than a slice of a long
    one (verified live).

    The gradient runs across the bar's THICKNESS, which is the **x** direction for
    BOTH panels — the non-obvious half of this, and measured rather than assumed.
    A Highcharts ``bar`` is a ``column`` whose SERIES GROUP is rotated (live:
    ``transform="translate(72,48) rotate(90 117 685) scale(-1 1)"``), so its points
    are authored in the un-rotated frame exactly like a column's: local x = the
    bar's thickness, local y = its length, and the rotation is what lays it
    horizontally on screen. An objectBoundingBox gradient is resolved in that LOCAL
    frame, so ``x1:0→x2:1`` shades across the thickness in both cases. Using y
    here instead shades along the bar's LENGTH, which reads as a fade rather than
    a bevel.

    ``mirrored`` is the second half of that transform and is easy to miss: the bar
    group is ``rotate(90 …) scale(-1 1)``, and the **scale(-1 1) MIRRORS local x**,
    so an un-mirrored gradient puts the design's white specular stop at the bar's
    BOTTOM edge on screen and the dark stop on top — a bevel lit from underneath.
    Pass ``mirrored=True`` for the rotated ``bar`` panel; the hedge ``column``
    group carries no such flip, so it stays False and is lit from its left edge."""
    x1, x2 = (1, 0) if mirrored else (0, 1)
    return {"linearGradient": {"x1": x1, "y1": 0, "x2": x2, "y2": 0},
            "stops": bevel_stops(hexc)}


def glow(hexc, width=GLOW_WIDTH):
    """A centred (zero-offset) shadow in the bar's OWN colour — i.e. a glow.

    Highcharts honours ``shadow`` per SERIES only; a per-POINT shadow is silently
    dropped (probed live — the point carries no ``filter`` attribute at all). That
    is why the bar and hedge panels split their data into one series per sign
    instead of colouring points within a single series."""
    return {"color": hexc, "width": width, "offsetX": 0, "offsetY": 0, "opacity": 1}


def line_annotations(spot, flip, walls, balanced=()):
    """Reference-line labels (Spot / Gamma flip / walls) as ``{value, text, color}``.

    Walls are labeled by side: ``Call wall`` (strike ≥ spot, resistance) or
    ``Put wall`` (strike < spot, support). Consumed by ``bar_figure`` to build the
    strike-axis plotLine labels. ``balanced`` adds a ``Balanced`` label per strike
    whose calls and puts nearly cancel."""
    anns = []
    if spot is not None:
        anns.append({"value": spot, "text": f"Spot {_fmt.price(spot)}", "color": SPOT_COLOR})
    if flip is not None:
        anns.append({"value": flip, "text": f"Gamma flip {_fmt.price(flip)}", "color": FLIP_COLOR})
    for w in (walls or []):
        call = spot is None or w >= spot
        anns.append({"value": w, "text": f"{'Call' if call else 'Put'} wall {_fmt.price(w)}",
                     "color": CALL_WALL_COLOR if call else PUT_WALL_COLOR})
    for k in balanced or ():
        if _is_level(k):
            anns.append({"value": k, "text": f"Balanced {_fmt.price(k)}",
                         "color": BALANCED_COLOR})
    return anns


def _level_plot_line(value, text, color):
    """One horizontal reference line (+ right-aligned label) for the strike axis."""
    return {"value": value, "color": color, "width": 1, "dashStyle": "Dash",
            "zIndex": 4,
            "label": {"text": text, "align": "right", "x": -6, "y": -4,
                      "style": {"color": color, "fontSize": "10px"}}}


def _is_level(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def wall_plot_lines(spot, walls, flip=None, projected_flip=None, balanced=(),
                    origin=None):
    """Gamma-flip + Call/Put wall (+ projected EOD flip) levels as yAxis plotLines —
    horizontal, so they run ACROSS the heatmap's full time axis.

    The bar chart already marks these levels on the shared strike axis; extending
    them over the heatmap shows where price sat relative to the flip and the walls
    at every point in the session, not just now. Naming/colors match
    ``line_annotations`` so the two panels read as one.

    ``projected_flip`` is where the DEX curve crosses zero once the 0-DTE book's
    deltas are advanced to the 15:00 CT close by CHARM at flat spot (engine
    ``compute_projected_flip``). It is a 0-DTE DELTA concept, not this view's own
    metric, so it is drawn on EVERY view as a shared reference and labeled
    "Proj. flip" in its own color — the gap between it and the actual flip IS the
    hedging drift, expressed in price. ``None`` on any symbol whose nearest expiry
    isn't today (most of them). Non-numeric levels are skipped rather than raising.

    ``origin`` (the spot frame) draws each line at its distance from that price.
    The LABEL keeps the level's own price: only where the line sits changes."""
    out = []

    def _at(level):
        return level - origin if _is_level(origin) else level

    if _is_level(flip):
        out.append(_level_plot_line(_at(flip), f"Gamma flip {_fmt.price(flip)}",
                                    FLIP_COLOR))
    if _is_level(projected_flip):
        out.append(_level_plot_line(
            _at(projected_flip), f"Proj. flip {_fmt.price(projected_flip)}",
            PROJ_FLIP_COLOR))
    for w in (walls or []):
        if not _is_level(w):
            continue
        call = spot is None or w >= spot
        out.append(_level_plot_line(_at(w),
                                    f"{'Call' if call else 'Put'} wall {_fmt.price(w)}",
                                    CALL_WALL_COLOR if call else PUT_WALL_COLOR))
    # Strikes whose calls and puts nearly cancel: empty in a net heatmap, so they
    # are named here, across both panels, like any other level.
    for k in balanced or ():
        if _is_level(k):
            out.append(_level_plot_line(_at(k), f"Balanced {_fmt.price(k)}",
                                        BALANCED_COLOR))
    return out


# Symmetric colour clamp for a heatmap z-grid: a high percentile of the absolute
# cell, not the raw max, so a few extreme strikes do not wash out the mid-range.
# The function lives with the other scale rules (gamma_heat.py); the old name
# stays because the tests use it.
_robust_zmax = _heat.robust_max


def _refloat_keys(d):
    """Cast a dict's keys back to float (JSON round-trips float keys → strings).

    The service's per-strike dicts (``{strike_float: {call,put,net}}``) and the
    history rows' grid dicts are stored in Redis as JSON, which stringifies dict
    keys. The pure builders (``bars_from_gex``/``heatmap_matrix``) sort + numeric-
    compare strikes and so REQUIRE float keys. This re-floats them, tolerating
    already-float keys (idempotent) and non-castable keys (passed through). Values
    are untouched. Non-dict input → ``{}``."""
    if not isinstance(d, dict):
        return {}
    out = {}
    for k, v in d.items():
        try:
            out[float(k)] = v
        except (TypeError, ValueError):
            out[k] = v
    return out


def _window_side(n_side=None):
    """Strikes shown each side of spot (bars + heatmap window): the caller's, else
    ``config/gamma_heat.toml [window] n_side``. Read at CALL time, so a saved
    change needs no restart, and it is the number options_svc crops the published
    history to (it reads the same key)."""
    return _heat_cfg.n_side() if n_side is None else n_side


def strikes_around(strikes, spot, n_side=None):
    """The nearest ``n_side`` strikes at/below spot + ``n_side`` strictly above.

    A FIXED COUNT (not a ±% band) so the bar/heatmap window holds a consistent
    number of strikes through the day — the candles/cells stay the same size as
    spot drifts. Lower-priced names with fewer listed strikes naturally get a
    smaller window (slicing just returns what exists). Returns sorted floats; an
    unusable spot returns all numeric strikes sorted."""
    n_side = _window_side(n_side)
    s = sorted(set(x for x in (strikes or []) if isinstance(x, (int, float))))
    if not isinstance(spot, (int, float)):
        return s
    below = [x for x in s if x < spot][-n_side:]   # n nearest strictly below spot
    above = [x for x in s if x > spot][:n_side]     # n nearest strictly above spot
    at = [x for x in s if x == spot]                # the at-spot strike, if listed
    return below + at + above


def bars_from_gex(data, spot, n_side=None, mode="net"):
    """Per-strike net exposure for the ``n_side``-each-side window around spot.

    A fixed strike COUNT (see ``strikes_around``) — not a ±% band — so the bar
    count (hence candle width) is consistent through the session. Returns empty
    bars when ``spot`` is missing (e.g. a weekend/off-hours snapshot with no
    underlying price).

    ``mode`` is the heatmap's value (``gamma_heat.VALUES``): ``nets`` then holds
    that value per strike, a strike that has none gets NO bar (never a zero
    one), and ``projected`` is all None, the projected close being a net figure.
    """
    gex = (data or {}).get("gex") or {}
    if not isinstance(spot, (int, float)):
        return {"strikes": [], "nets": [], "colors": [], "hovers": [], "projected": []}
    # Each strike's OWN 0-DTE charm drift (the engine's per-strike drift map).
    # Present only while the nearest expiry is today, and only on the strikes that
    # actually hold 0-DTE interest — so `projected` is None elsewhere and the chart
    # skips drawing an outline that would just sit on top of the solid bar.
    drift = (data or {}).get("hedge_drift_by_strike") or {}
    window = set(strikes_around(gex.keys(), spot, n_side))
    strikes, nets, colors, hovers, projected = [], [], [], [], []
    for strike in sorted(gex):
        if strike not in window:
            continue
        cell = gex[strike] or {}
        net = cell.get("net", 0.0) if mode == "net" else _heat.cell_value(cell, mode)
        if net is None:
            continue
        strikes.append(strike)
        nets.append(net)
        colors.append(BAR_POS_COLOR if net >= 0 else BAR_NEG_COLOR)
        d = drift.get(strike) if mode == "net" else None
        projected.append(net + d if isinstance(d, (int, float))
                         and not isinstance(d, bool) else None)
        hovers.append(f"{_fmt.strike(strike)}: {_heat.VALUES[mode].lower()} {net:,.0f} "
                      f"(C {cell.get('call', 0):,.0f} / P {cell.get('put', 0):,.0f})")
    return {"strikes": strikes, "nets": nets, "colors": colors, "hovers": hovers,
            "projected": projected}


def union_range(yrange, values, pad_frac=0.01):
    """Expand a ``[lo, hi]`` y-range to include all numeric ``values`` (e.g. the
    intraday spot path), with a small pad so an extreme point isn't flush to the
    edge. Returns ``yrange`` unchanged when there are no numeric values.

    Used so the heatmap's overlaid spot-price line is never clipped when the
    underlying drifted outside the near-spot strike window the bars/heatmap share."""
    nums = [v for v in (values or []) if isinstance(v, (int, float))]
    if not nums:
        return yrange
    lo, hi = yrange
    lo2, hi2 = min(lo, min(nums)), max(hi, max(nums))
    span = hi2 - lo2
    pad = span * pad_frac if span else 0.0
    return [lo2 - pad, hi2 + pad]


def bar_yrange(strikes, spot, pad_frac=0.04):
    """Y-axis [lo, hi] tight to the strikes that actually have bars.

    Pads the strike span by ``pad_frac`` so the outermost bars aren't clipped.
    Falls back to a narrow band around spot when there are no bars.
    """
    spot_ok = isinstance(spot, (int, float))
    if not strikes:
        return [spot * 0.98, spot * 1.02] if spot_ok else [0.0, 1.0]
    lo, hi = min(strikes), max(strikes)
    span = hi - lo
    pad = span * pad_frac if span else (max(spot * 0.002, 1.0) if spot_ok else 1.0)
    return [lo - pad, hi + pad]


# The strike/heatmap flex split, (strike, heat), from config/gamma_heat.toml
# [layout] heat_share (0.75 since 2026-10-25; 0.60 before). Read once at import:
# _INIT_FLEX creates the columns at it, so a per-paint read could move a column
# the first paint does not reflow. Rounded so the flex class stays short.
_STRIKE_HEAT_SPLIT = (round(1.0 - _heat_cfg.heat_share(), 2),
                      round(_heat_cfg.heat_share(), 2))


# Collector status-bar color → Tailwind arbitrary-value class. The finite color set
# comes from gex_status.classify_collector_status ({green, red, gray, #c48b00}); the
# compute default/fallback is #666666. Exact values preserved as text-[…] classes.
_STATUS_CLASS = {
    "green": "text-[green]",
    "red": "text-[red]",
    "gray": "text-[gray]",
    "#c48b00": "text-[#c48b00]",
}
_STATUS_FALLBACK = "text-[#666666]"
# The full set the reactive status label may carry — removed before each repaint so
# colors don't accumulate across version-poll repaints.
_ALL_STATUS = " ".join(sorted(set(_STATUS_CLASS.values()) | {_STATUS_FALLBACK}))


def status_color_class(color):
    """Map a gex_status collector color to its static Tailwind class (fallback gray)."""
    return _STATUS_CLASS.get(color, _STATUS_FALLBACK)


def status_strip_text(gex_status, summary, countdown):
    """One-line '·'-separated status strip: the named market session + last/next
    scan + next-refresh countdown + the per-view summary. The collector STATUS
    WORD is rendered separately (colored), so it's not included here.

    The session leads with Cboe's own vocabulary (GTH / Regular / Curb / Closed).
    It is the context for everything after it: during GTH only the ~7
    ETH-eligible symbols are collected, so "Last scan" can legitimately point at
    yesterday. Defensive: missing scan fields → em-dashes, and an absent or
    empty session is OMITTED rather than rendered as a bogus 'Session —' (a view
    cached before the field existed, or a degraded one, reports no session).
    """
    st = gex_status or {}
    parts = []
    if st.get("session"):
        parts.append(f"Session {st['session']}")
    parts += [f"Last scan {st.get('last_scan') or '—'}",
              f"Next scan {st.get('next_scan') or '—'}"]
    if isinstance(countdown, int):
        parts.append(f"Next refresh {countdown // 60}:{countdown % 60:02d}")
    if summary:
        parts.append(summary)
    return "  ·  ".join(parts)


def flex_class(grow, grow2=1, basis="0%"):
    """Runtime arbitrary-value Tailwind class for a continuous flex ratio.

    The bar/heatmap split is a continuous weight (``_STRIKE_HEAT_SPLIT``) with no
    finite palette, so it uses a JIT-generated
    arbitrary class (`_` = space). Reset per repaint via .classes(remove=prev, add=new)."""
    return f"flex-[{grow}_{grow2}_{basis}]"


# Initial bar/heatmap split: the split the first paint shows, so that paint moves
# no column. The heatmap element is created once and only reflowed after, and a
# 50/50 start left it half the row wide when the move to 40/60 was not caught
# (2026-10-22). Single source of truth so the box-creation inits and the
# flex_cur seed in render() can't drift apart.
_INIT_FLEX = {"chart": flex_class(_STRIKE_HEAT_SPLIT[0]),
              "heat": flex_class(_STRIKE_HEAT_SPLIT[1])}


def bar_figure(data, spot, view="GEX", walls=None, flip=None, n_side=None, height=680,
               yrange=None, mode="net", balanced=(), scale="adaptive", lock=None,
               frame="strike", half=None, show="level", change_window_min=30,
               basis=None, contours=None, smooth=None):
    """Highcharts horizontal-bar options for one view (dark, beveled, labeled).

    ``smooth`` is the heatmap's too, and ignored: the bars are the profile as
    it stands and are never averaged.
    ``contours`` is the heatmap's and is ignored here: both builders take one
    set of keywords (``HeatControls.read``).

    In a Highcharts ``bar`` chart the category axis (``xAxis``) is vertical, so the
    STRIKE axis is ``xAxis`` (linear, with the spot/flip/wall reference plotLines)
    and the exposure axis is ``yAxis``. ``yrange`` (when given) overrides the auto
    near-spot window — used to align the strike axis with the intraday heatmap's.

    ``mode`` is the heatmap's value. Net, Calls and Puts draw one bar per strike.
    Size draws TWO, the strike's calls and its puts, so a strike whose sides
    cancel is two equal opposing bars. The series count is three in every mode.

    With ``scale="locked"`` and a ``lock`` (the snapshot's ``scale_lock``) the
    exposure axis holds at the lock's extent, so a bar's length means the same
    amount all session. It is a SOFT extent: a bar larger than the lock widens
    the axis and is drawn whole, never clipped at the edge.

    ``frame="spot"`` measures the strike axis from ``spot``: every bar and every
    level sits at its distance from price, so the panel still shares one vertical
    axis with a heatmap drawn in the spot frame (``half`` is that frame's height
    and is the heatmap's to use; the caller hands both panels one ``yrange``).

    ``show`` other than ``"level"`` draws how each strike has CHANGED: its value
    now less its value in ``basis``, the grid the heatmap's last column is
    measured from (``gamma_heat.basis_grid``). A strike the basis does not hold
    gets no bar, and with no basis at all (nothing old enough yet) there are no
    bars: never the level under a title that says change."""
    b = bars_from_gex(data, spot, n_side, mode)
    changed = show != "level"
    label = _view_label(view)
    held = _heat.bar_max(lock, mode) if scale == "locked" else None
    yr = yrange if yrange is not None else bar_yrange(b["strikes"], spot)
    from_spot = frame == "spot" and _is_level(spot)

    def _at(level):
        """A strike or a level as this panel's axis draws it."""
        return level - spot if from_spot else level

    def _pt(strike, value, colour, hover):
        return {"x": _at(strike), "y": value, "color": bevel_fill(colour, mirrored=True),
                "borderColor": _darker(colour), "borderWidth": 1,
                "custom": {"hover": hover}}

    # Split by SIGN into two series. Highcharts applies `shadow` (the design's glow)
    # per SERIES — a per-point shadow is silently dropped — so one glow colour per
    # series is the only way each side can glow its own colour. Each point still
    # carries its own bevelled gradient fill.
    pos_pts, neg_pts = [], []
    if changed:
        gex = (data or {}).get("gex") or {}

        def _moved(strike, value):
            """This strike's change in ``value`` since the basis, or None."""
            now = _heat.cell_value(gex.get(strike), value)
            was = _heat.cell_value((basis or {}).get(strike), value)
            return None if now is None or was is None else now - was

        for s in b["strikes"] if isinstance(basis, dict) else ():
            sides = ("call", "put") if mode == "size" else (mode,)
            moved = [_moved(s, side) for side in sides]
            if None in moved:
                continue
            hover = (f"{_fmt.strike(s)}: " + " / ".join(
                f"{_heat.VALUES[side].lower()} change {m:+,.0f}"
                for side, m in zip(sides, moved)))
            if mode == "size":
                pos_pts.append(_pt(s, moved[0], BAR_POS_COLOR, hover))
                neg_pts.append(_pt(s, moved[1], BAR_NEG_COLOR, hover))
            else:
                up = moved[0] >= 0
                (pos_pts if up else neg_pts).append(
                    _pt(s, moved[0], BAR_POS_COLOR if up else BAR_NEG_COLOR, hover))
    elif mode == "size":
        # Calls into the first series and puts into the second, at the SAME
        # strike. (Charm and vanna can hold both sides on one side of zero; the
        # two bars then overlap and the tooltip carries both numbers.)
        gex = (data or {}).get("gex") or {}
        for s, h in zip(b["strikes"], b["hovers"]):
            pos_pts.append(_pt(s, _heat.cell_value(gex[s], "call"), BAR_POS_COLOR, h))
            neg_pts.append(_pt(s, _heat.cell_value(gex[s], "put"), BAR_NEG_COLOR, h))
    else:
        for s, n, c, h in zip(b["strikes"], b["nets"], b["colors"], b["hovers"]):
            (pos_pts if n >= 0 else neg_pts).append(_pt(s, n, c, h))
    plotlines = [_strike_plotline(_at(a["value"]),
                                  a["color"],
                                  "Solid" if a["text"].startswith("Spot") else
                                  ("Dash" if "flip" in a["text"] else "Dot"),
                                  a["text"])
                 for a in line_annotations(spot, flip, walls, balanced)]
    fig = _base_chart("bar", height)
    # Transparent so the page background shows through — matches the heatmap panel
    # (and the candlestick graph) instead of the lighter DARK_BG box.
    fig["chart"]["backgroundColor"] = "transparent"
    # Shared plot geometry so the Strike axis aligns pixel-for-pixel with the heatmap.
    fig["chart"]["marginTop"] = _PLOT_MARGIN_TOP
    fig["chart"]["marginBottom"] = _PLOT_MARGIN_BOTTOM
    fig.update({
        "title": {"text": f"{label} by strike"
                          + ("" if mode == "net" else f" · {_heat.VALUES[mode]}")
                          + (f" · {_heat.show_suffix(show, change_window_min)}"
                             if changed else ""),
                  "style": {"color": FONT}},
        # A Highcharts bar chart reverses its xAxis by default (low strike at top);
        # reversed=False restores high strikes at the TOP, matching the heatmap's
        # linear strike axis so the two panels line up. startOnTick/endOnTick False
        # pins the axis to EXACTLY [yr0, yr1] (no tick-snapping) so the vertical band
        # matches the heatmap's yAxis exactly.
        "xAxis": {**_dark_axis("From spot" if from_spot else "Strike"),
                  "min": yr[0], "max": yr[1],
                  "reversed": False, "startOnTick": False, "endOnTick": False,
                  # A strike prints two places: 450.00, never 450. So does a
                  # distance from spot (20.00, -12.50). ⚠ Highcharts' format
                  # strings ignore a ``+`` flag (seen in the browser: it printed
                  # 20.00), so none is written; the axis title says what it is.
                  "labels": {"style": {"color": FONT}, "format": "{value:.2f}"},
                  "plotLines": plotlines},
        "yAxis": {**_dark_axis(label),
                  # ALWAYS emitted, None when not locked: the chart is updated in
                  # place, and an omitted key would leave the last locked extent.
                  "softMin": -held if held else None,
                  "softMax": held if held else None,
                  "plotLines": [{"value": 0, "color": "#777777", "width": 1, "zIndex": 3}]},
        "tooltip": {"backgroundColor": "#222222", "borderColor": "#444444",
                    "style": {"color": FONT, "fontSize": "11px"},
                    "headerFormat": "", "pointFormat": "{point.custom.hover}"},
        # grouping False so the projected outline OVERLAYS its bar instead of being
        # drawn beside it (which would halve the bar width and break the alignment
        # with the heatmap).
        # crisp False: with crisping ON, a bar whose value is exactly 0 gets its
        # 1px border subtracted from a 0-height rect, so Highcharts emits
        # height="-1" and the browser logs 'A negative value is not valid'. Purely
        # a console warning (nothing renders wrong), but a zero-net strike is
        # routine here, so silence it at the source rather than live with the noise.
        "plotOptions": {"bar": {"pointPadding": 0.04, "groupPadding": 0,
                                "borderRadius": 0, "grouping": False,
                                "crisp": False}},
        "series": [
            {"type": "bar", "name": "Call gamma", "data": pos_pts,
             "colorByPoint": False, "shadow": glow(BAR_POS_COLOR)},
            {"type": "bar", "name": "Put gamma", "data": neg_pts,
             "colorByPoint": False, "shadow": glow(BAR_NEG_COLOR)},
        ],
    })
    # Projected close: each strike's net after ITS OWN 0-DTE charm drift. Drawn as an
    # outline ON TOP of the solid bar (transparent fill) so it reads whether the
    # projection EXTENDS past the current bar or pulls back INSIDE it — a filled bar
    # behind would be invisible in the pull-back case. Amber, matching the projected
    # flip line. Omitted entirely when the symbol has no 0-DTE book.
    proj_pts = [{"x": _at(s_), "y": pv,
                 "custom": {"hover": f"{_fmt.strike(s_)}: projected close {pv:,.0f}"}}
                for s_, pv in zip(b["strikes"], b.get("projected") or [])
                if isinstance(pv, (int, float)) and not isinstance(pv, bool)]
    if changed:
        proj_pts = []       # the projected close is a level, not a change
    # ALWAYS emitted, empty when the symbol has no 0-DTE book. This element is
    # updated IN PLACE and Highcharts REPLACES rather than updates series when the
    # count changes — leaving stray paths and shifted colorIndexes, the same trap
    # heatmap_figure documents. Appending this conditionally made the count swing
    # 1↔2 between symbols; with the sign split it is now a fixed 3.
    fig["series"].append({
        "type": "bar", "name": "Projected close", "data": proj_pts,
        "color": "transparent", "borderColor": PROJ_FLIP_COLOR, "borderWidth": 1,
        "enableMouseTracking": True,
        "states": {"inactive": {"enabled": False}, "hover": {"enabled": False}},
    })
    return fig


def _fmt_ts(value):
    """Format an epoch-seconds timestamp as HH:MM; pass strings through."""
    if isinstance(value, (int, float)):
        import datetime as dt
        return dt.datetime.fromtimestamp(value).strftime("%H:%M")
    return str(value)


def _cell_net(cell):
    """Net value from a grid cell — handles both {call,put,net} dicts and bare numbers."""
    if isinstance(cell, dict):
        return cell.get("net")
    return cell


def heatmap_matrix(rows, mode="net"):
    """(x=times, y=strikes, z=[y][x]) of net exposure from gex_history rows.

    Each row is (ts, spot, flip, top_pos, top_neg, net_total, grid_dict) where
    grid_dict maps strike -> {call, put, net} (or a bare net number). Strikes
    whose net is zero across every snapshot are dropped (keeps the heatmap on the
    active strikes near spot instead of the full 3000–9800 chain).

    ``mode`` picks the number a cell draws (``gamma_heat.cell_value``): calls,
    puts or size instead of net. Net is the default and reads cells exactly as
    it always did; the other modes drop a strike that is zero in THAT value.
    """
    if not rows:
        return {"x": [], "y": [], "z": [], "spots": []}
    x = [_fmt_ts(r[0]) for r in rows]
    spots = [r[1] if isinstance(r[1], (int, float)) else None for r in rows]
    grids = [r[6] or {} for r in rows]
    val = _cell_net if mode == "net" else (lambda cell: _heat.cell_value(cell, mode))
    strikes = sorted({s for g in grids for s, cell in g.items() if val(cell)})
    z = [[val(g.get(s) or {}) for g in grids] for s in strikes]
    return {"x": x, "y": strikes, "z": z, "spots": spots}


def _session_rows(rows, forward):
    """``(collected + projected rows, the projected afternoon's series)``: the
    rows ``heatmap_figure`` draws, one a minute to the close while the session
    runs (``gamma_heat.forward_series``)."""
    rows = list(rows or [])
    band = _heat.forward_series(forward, rows[-1][0] if rows else None)
    return rows + band["rows"], band


def heatmap_categories(rows, forward=None):
    """The heatmap's FULL x-axis categories: the collected minutes and the
    projected ones to the close.

    The hedge panel below the heatmap is a SEPARATE element whose only job is to
    read vertically against it, so it must be built on THIS list, not on the
    collected times alone: from the open the band widens the axis to the whole
    session, and a hedge panel spanning only the collected minutes would stretch
    them across it. Built from the same rows ``heatmap_figure`` draws (a test
    pins the two together)."""
    return list(heatmap_matrix(_session_rows(rows, forward)[0])["x"])


def _pin_time_axis(axis, categories):
    """Pin a category time axis to EXACTLY ``len(categories)`` column slots.

    Highcharts derives axis extremes from the series DATA, so two panels sharing a
    category list still scale independently: the hedge series starts at the first
    minute with a 0-DTE book and stops at the last collected column, while the
    heatmap runs the whole session plus its projection band. Unpinned, those bars
    stretch across the full width and land nowhere near the cells above them.
    Both panels pin the same 0 … n-1 band instead (xAxis start/endOnTick
    default False, so the values are honoured exactly); each pads itself half a
    column each end for its columns, so the band is exactly n column slots.

    The first and last COLUMN, not their outer edges: the heatmap's picture is
    one canvas pixel per minute over round(max - min) + 1 pixels, so pinned at
    -0.5 … n-0.5 it held n + 1 pixels for n minutes and drew every minute half a
    column right of its place on the axis (measured 2026-10-14). On 0 … n-1 the
    pixels are the columns. One category keeps -0.5 … 0.5: a zero-width range
    has no picture at all. No categories → no pin: an empty range renders as a
    broken plot band."""
    if len(categories or ()) > 1:
        axis["min"], axis["max"] = 0, len(categories) - 1
    elif categories:
        axis["min"], axis["max"] = -0.5, 0.5
    return axis


def _coloraxis(zmax):
    """Diverging RdYlGn color axis, symmetric about zero (so net 0 = yellow)."""
    ca = {"stops": HEAT_STOPS, "labels": {"enabled": False}}
    if zmax:
        ca["min"], ca["max"] = -zmax, zmax
    return ca


# Candle/OHLC up / down. Deliberately NOT the plasma pair: these encode PRICE
# direction, where green/red is the universal convention and cyan/magenta would
# collide with the call/put meaning carried by every other mark on the panel.
UP_COLOR, DOWN_COLOR = "#7fd1a3", "#e79a9a"

# 0-DTE hedge pressure: dealers must BUY into the close / must SELL. Kept as its
# own pair rather than reusing UP/DOWN_COLOR — that pair also serves the candles,
# and the hedge panel moved to the plasma scheme while the candles did not.
HEDGE_BUY_COLOR = POS_COLOR
HEDGE_SELL_COLOR = NEG_COLOR


def ohlc_bars(spots, interval):
    """``[[x, open, high, low, close], …]`` from the per-snapshot spot samples.

    Spot is stored as a 1-min POINT SAMPLE, not a bar, so bars are derived the way
    any charting tool builds them from a sampled series: ``open`` is the PREVIOUS
    bar's close (carried forward, so bars are contiguous and even a 1-min bar has a
    body — that minute's move — instead of a degenerate O==H==L==C dash), and
    high/low span that open plus this bucket's samples. ``x`` is the bucket's
    CENTRE column so the bar sits over the heatmap cells it summarizes.

    HONEST LIMIT: highs/lows are sampled once a minute, so wicks understate the
    true intra-minute extremes — these are bars over the same series the spot line
    draws, not exchange bars. Buckets with no usable sample emit no bar; a None
    sample is skipped rather than read as 0 (which would spike the low). Never
    raises."""
    try:
        step = int(interval)
    except (TypeError, ValueError):
        return []
    if step <= 0:
        return []
    out, prev_close = [], None
    spots = list(spots or [])
    for start in range(0, len(spots), step):
        chunk = spots[start:start + step]
        vals = [v for v in chunk
                if isinstance(v, (int, float)) and not isinstance(v, bool)]
        if not vals:
            continue
        o = prev_close if prev_close is not None else vals[0]
        c = vals[-1]
        out.append([start + (len(chunk) - 1) // 2, o, max([o] + vals),
                    min([o] + vals), c])
        prev_close = c
    return out


def candle_points(bars):
    """(body, wick) point lists for the candle/OHLC overlay.

    Candlesticks are a Highcharts STOCK series, and loading the stock module
    breaks this chart outright — it patches ``Chart.update``, which this heatmap
    depends on for its flicker-free in-place refresh, leaving the chart with zero
    series (live-verified). So the bars are drawn from two core series instead:
    a ``columnrange`` body (open→close) and an ``errorbar`` wick (low→high), each
    point carrying its OWN color so up and down bars are distinguishable within
    one series."""
    body, wick = [], []
    for b in (bars or []):
        try:
            x, o, hi, lo, c = b[0], b[1], b[2], b[3], b[4]
        except (TypeError, IndexError):
            continue
        color = UP_COLOR if c >= o else DOWN_COLOR
        body.append({"x": x, "low": min(o, c), "high": max(o, c), "color": color})
        wick.append({"x": x, "low": lo, "high": hi, "color": color,
                     "stemColor": color, "whiskerColor": color})
    return body, wick


def hedge_points(hedge_rows, col_ts=None):
    """``[[x, $B, color], …]`` for the hedge-pressure panel.

    x is the heatmap COLUMN carrying that row's timestamp — ``col_ts`` is the
    heatmap rows' ts in column order, and a row whose ts is not a column is
    DROPPED. Row position is not a column index: ``load_hedge_series`` skips
    minutes with a NULL pressure (the column is only written while the nearest
    expiry is today), and the two series are RTH-filtered independently, so one
    missing minute would slide every later bar a column left — under the wrong
    cells, which is exactly what the panel exists to be compared against. With no
    ``col_ts`` it falls back to the row index (callers with no heatmap to align
    to).

    Dollars are converted to BILLIONS (raw values run to 1e9+ and are unreadable),
    and each point is colored by SIGN — positive means dealers must BUY into the
    close, negative SELL — so a flip from one to the other is visible at a glance.
    The colours are the plasma pair (``HEDGE_*_COLOR``), which ``hedge_figure`` also
    partitions its two series on."""
    # First column wins a duplicated ts; the collector writes one row per view per
    # boundary, so a repeat means a re-run, and the earlier column is the one the
    # heatmap drew.
    index = None
    if col_ts is not None:
        index = {}
        for i, t in enumerate(col_ts):
            index.setdefault(t, i)
    out = []
    for i, r in enumerate(hedge_rows or []):
        v = (r or {}).get("hedge_pressure")
        if not isinstance(v, (int, float)) or isinstance(v, bool):
            continue
        if index is None:
            x = i
        else:
            x = index.get((r or {}).get("ts"))
            if x is None:
                continue
        out.append([x, round(v / 1e9, 4),
                    HEDGE_BUY_COLOR if v >= 0 else HEDGE_SELL_COLOR])
    return out


def hedge_summary_text(hedge_rows):
    """One-line read of the CURRENT hedge pressure ('' when there is none)."""
    pts = [r.get("hedge_pressure") for r in (hedge_rows or [])
           if isinstance((r or {}).get("hedge_pressure"), (int, float))]
    if not pts:
        return ""
    v = pts[-1]
    side = "buy" if v >= 0 else "sell"
    return (f"0-DTE hedge pressure {'+' if v >= 0 else '-'}${abs(v)/1e9:.2f}B — "
            f"dealers must {side} into the close if spot holds")


def hedge_figure(hedge_rows, times, height=150, col_ts=None):
    """Compact signed-column panel of 0-DTE hedge pressure over the session.

    Its OWN element, below the heatmap: pressure is in DOLLARS while the heatmap's
    y-axis is STRIKE (and is pixel-aligned to the bar chart), so it cannot share
    that axis. Horizontal alignment is therefore something this figure has to
    reproduce rather than inherit, and it takes BOTH halves of it: ``times`` is
    the heatmap's full category list (``heatmap_categories`` — projection band
    included, so a column is the same width in both panels) and ``col_ts`` maps
    each pressure reading onto the column holding its timestamp. Both panels also
    run marginLeft/marginRight 0, so equal category counts mean equal plot bands."""
    pts = hedge_points(hedge_rows, col_ts)
    fig = _base_chart("column", height)
    fig["chart"]["backgroundColor"] = "transparent"
    fig["chart"]["marginLeft"] = 0
    fig["chart"]["marginRight"] = 0
    fig.update({
        "title": {"text": None},
        "legend": {"enabled": False},
        "xAxis": _pin_time_axis(
            {**_dark_axis(), "categories": list(times or []),
             "labels": {"enabled": False}}, times),
        "yAxis": {**_dark_axis(), "title": {"text": None},
                  "labels": {"enabled": False},
                  "plotLines": [{"value": 0, "color": "#42506b", "width": 1,
                                 "zIndex": 3}]},
        # Split by SIGN for the same reason as the bar panel: the glow is a
        # per-SERIES shadow, so buy-side and sell-side need their own series to
        # glow their own colour. Both are ALWAYS emitted (empty when that side has
        # no pressure) so the count stays fixed at 2 across in-place updates.
        "series": [
            {"type": "column", "name": name,
             "data": [{"x": x, "y": y, "color": bevel_fill(colour)}
                      for x, y, c in pts if (c == colour)],
             "borderWidth": 0, "groupPadding": 0.02, "pointPadding": 0.0,
             "shadow": glow(colour),
             # Same zero-height crisping warning as the bar chart — and pressure
             # legitimately decays to exactly 0 at the close, so it WILL happen daily.
             "crisp": False,
             "states": {"inactive": {"enabled": False}, "hover": {"enabled": False}},
             "enableMouseTracking": True,
             "tooltip": {"headerFormat": "",
                         "pointFormat": "Hedge {point.y:+,.2f}B"}}
            for name, colour in (("Hedge buy", HEDGE_BUY_COLOR),
                                 ("Hedge sell", HEDGE_SELL_COLOR))
        ],
    })
    return fig


def track_points(values):
    """[[time_index, level], …] for a level track, keeping None as a GAP.

    Nulls must be preserved rather than skipped: dropping them would shift every
    later point one column to the left, silently mis-dating the movement."""
    return [[i, v if isinstance(v, (int, float)) and not isinstance(v, bool) else None]
            for i, v in enumerate(values or [])]


def renew_contour_builds(fig):
    """A kept heatmap figure with its contour series numbered afresh.

    ``heatmap_figure`` gives each contour series a ``pointStart`` that is new on
    EVERY build (the comment there says why). A figure shared between tabs
    (``gamma_shared_fig``) is built once, so each paint of it gets new numbers
    here; the figure itself is shared and is not changed."""
    series = [dict(s, pointStart=next(_CONTOUR_BUILD))
              if s.get("type") == "scatter" and s.get("pointStart") else s
              for s in fig.get("series") or []]
    return {**fig, "series": series}


def heatmap_figure(rows, view="GEX", height=680, yrange=None, forward=None,
                   walls=None, spot=None, flip=None, levels=None,
                   show_tracks=False, spot_style="line", spot_interval=5,
                   projected_flip=None, mode="net", balanced=(), legend=None,
                   scale="adaptive", lock=None, frame="strike", half=None,
                   show="level", change_window_min=30, contours=None,
                   smooth=None):
    """Intraday strike×time Highcharts heatmap (dark, cell separators, concise
    hover) with the underlying spot-price line overlaid on the same (linear)
    strike axis. ``yrange`` (when given) sets the Strike axis range so it aligns
    with the bar chart's near-spot window.

    ``mode`` is the number each cell draws (``gamma_heat.VALUES``). It swaps the
    DATA inside the one heatmap series: the series count and the colour axis are
    the same in every mode. ``balanced`` are strikes to mark on the axis.
    ``legend`` (a dict, when given) receives the scale this paint used, for the
    strip beside the controls.

    ``scale`` is how the colours are set (``gamma_heat.SCALES``): ``adaptive``
    (the default, and what this chart always did) refits them to the visible
    cells; ``locked`` uses ``lock``, the snapshot's ``scale_lock`` for this
    view, so a colour is one amount all session; ``share`` draws each cell as a
    percentage of its own column.

    ``frame="spot"`` (``gamma_heat.FRAMES``) measures the vertical axis from spot:
    each column is resampled onto ``half`` strikes either side of its OWN spot, so
    price is a flat line at zero and the levels move. The three level tracks are
    measured from each column's own spot and follow ``show_tracks``, the spot overlay
    is always the line, and ``yrange`` is the caller's range in those units
    (``heat_yrange``). The projected rows hold the band's flat spot, so they
    resample like any other column.

    ``show`` (``gamma_heat.SHOWS``) other than ``"level"`` draws how each cell has
    CHANGED: less the same strike's cell in the session's first column
    (``"open"``) or ``change_window_min`` minutes earlier (``"window"``). The
    change is taken per STRIKE, before any frame transform, and a strike with no
    reading at the basis is a gap. The scale is the value's own: a locked change
    cell as bright as a wall is as large as a wall.

    ``contours`` (``gamma_heat_config.contours()``, or None for off) overlays
    lines of equal value, taken from the grid EXACTLY as it is drawn (value,
    change, share and frame all applied) at fixed shares of the colour scale.
    They run across the projected afternoon too, dashed past "now". The two
    series exist either way, empty when off: the series count is fixed.

    ``smooth`` (``gamma_heat.smooth_args``, or None for off) averages each cell
    with the minutes and strikes around it BEFORE it is coloured: real smoothing
    of the values, where ``interpolation`` only blends the picture. It is applied
    to the grid in the frame being drawn and before the share is taken, so a
    column still shares out to 100%; the contours are traced from the smoothed
    cells; the tooltip says a cell is smoothed. It runs across "now" as well, so
    neither the colours nor the lines step there.

    ``forward`` (the view's band from its history payload, ``history_forward``)
    runs the chart to the close: one projected row a minute
    (``gamma_heat.forward_series``) joins the collected rows BEFORE every
    transform, so value, change, frame, smoothing, share, scale and contours all
    treat the session as one. Only what means "what happened" stays on the
    collected columns: the spot line, candles and level tracks. A dashed 'now'
    divider sits between the two, the spot line carries on flat at the band's
    spot, and the EM up/down cone is drawn over the projected columns."""
    n_obs = len(rows or [])
    rows, band = _session_rows(rows, forward)
    projected = len(band["rows"])
    m = heatmap_matrix(rows, mode)
    times, strikes, z = m["x"], m["y"], m["z"]
    changed = show != "level"
    if changed:
        z = _heat.delta(z, [r[0] for r in rows],
                        None if show == "open" else change_window_min)
    # Only build cells for strikes within the visible ``yrange`` window. GEX net is
    # ~0 away from spot (heatmap_matrix already drops those), but Charm/DEX/Vanna
    # are non-zero across the WHOLE chain (~250 strikes) — emitting all of them is
    # ~45k points to serialize + render every repaint when only the near-spot
    # window shows. Cropping here keeps every view as light as GEX.
    from_spot = frame == "spot"
    spots = m.get("spots") or []
    if yrange is not None and not from_spot:
        lo, hi = yrange
        vis = [yi for yi in range(len(strikes)) if lo <= strikes[yi] <= hi]
    else:
        # The spot frame takes every strike the rows hold: which ones a column
        # needs depends on where ITS spot was, and the service has already cropped
        # the history to the window around the path (gamma_window.crop_keep).
        vis = list(range(len(strikes)))
    # Fill an unevenly spaced ladder ($NDX quotes 5-wide near the money among
    # 10-wide) so the data grid matches the uniform grid `interpolation: True`
    # rasterizes onto — otherwise the finer strikes collide two-into-one row and
    # the unwritten cells between them read as vertical stripes. No-op (same lists
    # back) for every evenly spaced chain. MUST run on the VISIBLE strikes only:
    # the full chain spans ~3000-9800 with wide wing gaps, which would resample to
    # thousands of rows and be refused by the row cap.
    vstrikes, vz = uniform_strike_grid([strikes[yi] for yi in vis],
                                       [z[yi] for yi in vis])
    if from_spot:
        # Each column onto distances from its OWN spot. ``vstrikes`` are offsets
        # from here on; a column with no strikes around an offset is a gap there.
        vstrikes, vz = _heat.to_spot_frame(
            vstrikes, vz, spots, step=_strike_step(vstrikes),
            half=_window_side(half))
    if smooth:
        # The values themselves, averaged over neighbouring minutes and strikes.
        # Here, so it is the grid as framed, and before the share is taken.
        vz = _heat.smooth(vz, **smooth)
    if scale == "share":
        # Each cell as a percentage of its own column, over the strikes on screen.
        vz = _heat.share_of_column(vz)
    # Heatmap points [time_index, strike_value, net]: x is the time category index,
    # y is the ACTUAL strike (linear axis) so the continuous spot line overlays.
    data = [[xi, vstrikes[yi], vz[yi][xi]]
            for yi in range(len(vstrikes)) for xi in range(len(times))
            if vz[yi][xi] is not None]
    # Symmetric color clamp from the VISIBLE cells' 95th-percentile |net| (robust —
    # not the raw max) so a few extreme strikes don't wash the mid-range
    # colors to transparent on the flatter views (Charm / DEX / Vanna). A LOCKED
    # scale replaces it with the service's fixed figure for this view and value
    # (gamma_heat.scale_max), once the session has one.
    zmax = _heat.scale_max(vz, scale, lock, mode) or None
    # Row height = the (now uniform) ladder's spacing, so cells tile the window
    # densely and every canvas row has a strike to fill it.
    rowsize = _strike_step(vstrikes)
    # Blended look: interpolation renders one smooth image (no per-cell borders or
    # separator mesh); states.inactive disabled so nothing fades on hover/click.
    no_fade = {"inactive": {"enabled": False}, "hover": {"enabled": False}}
    series = [{"type": "heatmap", "name": "net", "data": data,
               "colsize": 1, "rowsize": rowsize,
               "interpolation": True, "borderWidth": 0, "states": no_fade,
               "tooltip": {"headerFormat": "",
                           "pointFormat": ("{point.y:.2f} from spot · " if from_spot
                                           else "Strike {point.y:.2f} · ")
                                          + _heat.VALUES[mode].lower()
                                          + (" change" if changed else "")
                                          + (" {point.value:.1f}% of column"
                                             if scale == "share"
                                             else " {point.value:,.0f}")
                                          # Not the reading that was stored.
                                          + (" (smoothed)" if smooth else "")}}]
    # Underlying price track (on the shared Strike axis; a line series ignores the
    # colorAxis so it isn't recolored by net value). Collected minutes only, then
    # carried on FLAT over the projected ones, which hold price where it is now.
    # Measured from spot it is a flat line at zero: price stands still and
    # everything else moves.
    spots, band_spot = spots[:n_obs], _fmt.num((forward or {}).get("spot"))
    spot_pts = [[xi, 0.0 if from_spot else sp] for xi, sp in enumerate(spots)
                if isinstance(sp, (int, float))]
    origin = band_spot if from_spot else 0.0
    xaxis_plotlines, em_up_pts, em_down_pts = [], [], []
    if projected:
        if band_spot is not None:
            spot_pts += [[n_obs + j, band_spot - (origin or 0.0)]
                         for j in range(projected)]
        if origin is not None:
            em_up_pts = [[n_obs + j, v - origin] for j, v in enumerate(band["up"])
                         if v is not None]
            em_down_pts = [[n_obs + j, v - origin] for j, v in enumerate(band["down"])
                           if v is not None]
        # 'now' between the last collected and the first projected column.
        xaxis_plotlines.append({"value": n_obs - 0.5, "color": "#8a93a3", "width": 1,
                                "dashStyle": "Dash", "zIndex": 4,
                                "className": "gamma-now-divider",
                                "label": {"text": "now", "style": {"color": FONT},
                                          "rotation": 0, "y": 12}})

    # Append the three line series in a FIXED order (Spot, EM up, EM down) so EVERY
    # view emits exactly 4 series (heatmap + these 3). A VARYING series count breaks
    # the in-place chart.update() — Highcharts replaces (not updates) series, shifting
    # colorIndex + leaving stray line paths — which rendered the heatmap as a mess of
    # thin lines when toggling GEX<->Charm/DELTA/Vanna. Empty data → an inert series.
    def _line_series(name, pts, color, **extra):
        s = {"type": "line", "name": name, "data": pts, "color": color,
             "marker": {"enabled": False}, "colorAxis": False, "states": no_fade,
             "tooltip": {"headerFormat": "", "pointFormat": name + " {point.y:,.2f}"}}
        s.update(extra)
        return s
    # Spot overlay: line, candles, or OHLC. All three series ALWAYS exist (empty
    # when not selected) so the series count stays fixed — see the note above. The
    # bar styles share one geometry: a columnrange BODY + an errorbar WICK. "OHLC"
    # is the same bars drawn thin, so it reads as a bar rather than a filled candle
    # (true left/right open-close ticks need the stock module, which breaks this
    # chart's in-place update — see candle_points).
    # ...and a candle of price against itself is nothing, so the spot frame
    # always draws the line.
    if from_spot:
        spot_style = "line"
    _bars = (ohlc_bars(spots, spot_interval)
             if spot_style in ("candle", "ohlc") else [])
    _body, _wick = candle_points(_bars)
    # The white track crosses bright cyan cores, so it carries the design's dark
    # halo — a series ``shadow``, NOT a second underlaid line series, because the
    # series COUNT is load-bearing for the in-place chart.update() (see above).
    series.append(_line_series("Spot", spot_pts if spot_style == "line" else [],
                               PRICE_LINE, lineWidth=2, enableMouseTracking=True,
                               shadow={"color": "rgba(0,0,0,0.85)", "width": 5,
                                       "offsetX": 0, "offsetY": 0, "opacity": 1}))
    series.append({
        "type": "columnrange", "name": "Spot candles", "data": _body,
        "colorAxis": False, "states": no_fade, "borderWidth": 0,
        "grouping": False, "enableMouseTracking": False,
        **({"pointWidth": 2} if spot_style == "ohlc" else {}),
    })
    series.append({
        "type": "errorbar", "name": "Spot wicks", "data": _wick,
        "colorAxis": False, "states": no_fade, "grouping": False,
        "whiskerLength": ("60%" if spot_style == "ohlc" else 0),
        "enableMouseTracking": False,
    })
    series.append(_line_series("EM up", em_up_pts, "#7fd1a3", lineWidth=1,
                               dashStyle="ShortDash", enableMouseTracking=False))
    series.append(_line_series("EM down", em_down_pts, "#e79a9a", lineWidth=1,
                               dashStyle="ShortDash", enableMouseTracking=False))
    # Level-movement tracks (toggleable): where the flip + walls sat at each
    # snapshot. SOLID, against the dashed static plotLines of the same color — so
    # the pair reads as "the level now" (dashed) and "how it got there" (solid).
    # Stepped, because a wall holds a strike then JUMPS to the next one; a smooth
    # line would imply levels that never existed. Emitted even when toggled off
    # (empty data) to keep the series count fixed — see the note above.
    lv = levels or {}
    for name, key, color in (("Flip track", "flip", FLIP_COLOR),
                             ("Call wall track", "call_wall", CALL_WALL_COLOR),
                             ("Put wall track", "put_wall", PUT_WALL_COLOR)):
        vals = lv.get(key) if show_tracks else None
        if from_spot and vals:
            # Each level less THAT column's spot. The switch decides in this
            # frame as in the other: drawn regardless, they could not be put away.
            vals = [v - sp if _is_level(v) and _is_level(sp) else None
                    for v, sp in zip(vals, spots)]
        pts = track_points(vals)
        series.append(_line_series(name, pts, color, lineWidth=1, step="left",
                                   enableMouseTracking=False))
    # Contour lines, one series a sign. ``scatter`` with a line width, not
    # ``line``: a contour doubles back in time and a line series needs its x in
    # order. Last in the list so every earlier series keeps its place.
    # ⚠ ``pointStart`` is not a start: the points carry their own x. It is a
    # number that is new on EVERY build, because a CHANGED ``pointStart`` makes
    # Highcharts rebuild the series. Updated in place it matches old and new
    # points by x and appends the rest, and a contour is drawn in the order of
    # its points: the lines came out joined by long straight strokes
    # (2026-10-10). Every build, not only one whose lines changed: a repaint
    # with the same lines is merged just the same, their x values repeating.
    # Past "now" a line is projected, so it is drawn dashed: a zone on the x
    # axis, which keeps the series count. ALWAYS emitted, [] with no band, or an
    # in-place update would merge the last band's dash into a chart without one.
    lines = (_heat.contours(vstrikes, vz, zmax, **contours) if contours and zmax
             else {"pos": [], "neg": []})
    # "Dash", not "ShortDash": on a 1px line ShortDash's 3-on 1-off reads as solid
    # at the chart's size (seen in the browser, 2026-10-23).
    zones = ([{"value": n_obs - 0.5}, {"dashStyle": "Dash"}] if projected else [])
    for name, key, color in (("Contours above zero", "pos", CONTOUR_ABOVE_COLOR),
                             ("Contours below zero", "neg", CONTOUR_BELOW_COLOR)):
        series.append({"type": "scatter", "name": name, "data": lines[key],
                       "pointStart": next(_CONTOUR_BUILD) if lines[key] else 0,
                       "color": color, "lineWidth": 1, "marker": {"enabled": False},
                       "colorAxis": False, "states": no_fade,
                       "zoneAxis": "x", "zones": zones,
                       "enableMouseTracking": False})
    # The bar chart already labels the Strike axis and the heatmap shares its EXACT
    # y-range, so hide the heatmap's (duplicate) strike labels + title and drop its
    # left-axis gutter — the cells butt directly against the bars.
    yaxis = {**_dark_axis(), "startOnTick": False, "endOnTick": False,
             "title": {"text": None}, "labels": {"enabled": False},
             # ALWAYS emit the key (empty when there are no levels): in-place
             # chart.update() MERGES options, so omitting it would leave the
             # previous view's flip/wall lines painted over the new view.
             "plotLines": wall_plot_lines(spot, walls, flip, projected_flip,
                                          balanced,
                                          origin=spot if from_spot else None)}
    if yrange is not None:
        yaxis["min"], yaxis["max"] = yrange[0], yrange[1]
    if legend is not None:
        legend.update(zmax=zmax, mode=mode, scale=scale)
    fig = _base_chart("heatmap", height)
    fig["chart"]["backgroundColor"] = "transparent"     # same as the candlestick graph
    _apply_wash(fig)     # blue→magenta wash behind the cells; quiet strikes stay lit
    # Shared plot geometry so the Strike axis aligns pixel-for-pixel with the bars.
    fig["chart"]["marginTop"] = _PLOT_MARGIN_TOP
    fig["chart"]["marginBottom"] = _PLOT_MARGIN_BOTTOM   # room for rotated time labels
    # No strike-label gutter (bars own that axis) → cells butt against the bar panel;
    # zero right margin → the heatmap runs to the panel's right edge.
    fig["chart"]["marginLeft"] = 0
    fig["chart"]["marginRight"] = 0
    # Press-and-hold tooltip hook must be on whatever options the element MOUNTS
    # with — _render_view overwrites the init fig's options before the client
    # mounts, so carry the load hook here too (load fires once at mount).
    fig["chart"]["events"] = {":load": _HEAT_PRESS_TOOLTIP_JS}
    fig.update({
        "title": {"text": f"{_view_label(view)} intraday "
                          + ("(distance from spot × time)" if from_spot
                             else "(strike × time)")
                          + ("" if mode == "net" else f" · {_heat.VALUES[mode]}")
                          + (f" · {_heat.show_suffix(show, change_window_min)}"
                             if changed else ""),
                  "style": {"color": FONT}},
        # No "Time" axis title — the HH:MM labels make it obvious, and the title was
        # getting clipped at the bottom edge under the rotated labels.
        "xAxis": _pin_time_axis(
            {**_dark_axis(), "categories": times,
             "labels": {"rotation": -45, "style": {"color": FONT}},
             "plotLines": xaxis_plotlines}, times),
        "yAxis": yaxis,
        "colorAxis": _coloraxis(zmax),
        "series": series,
    })
    # An interpolated heatmap with NO points throws on update ("Cannot destructure
    # property 'x'"), which can leave the open chart frozen. A session whose every
    # cell is zero (Schwab sent no Greeks, 2026-10-19) drops every strike, so it is
    # drawn plain. Set here, after the projection band has added its cells.
    series[0]["interpolation"] = bool(series[0]["data"])
    return fig


# Make the heatmap + spot-line tooltip PRESS-AND-HOLD (no hover text): a chart
# .events.load hook gates Highcharts' tooltip.refresh so it only paints while the
# left mouse button is held. On mousedown we flip the gate on and show the point
# under the cursor; while held, Highcharts' own mousemove → runPointActions →
# refresh keeps the popup following the cursor (works for the interpolated heatmap
# AND the line); on mouseup (anywhere) we hide it and gate off again. Plain hover
# shows nothing. Shipped as a NiceGUI ``:``-dynamic-property → ``new Function``;
# installed ONCE at element creation (load fires once) and survives in-place option
# updates (heatmap_figure never re-sets the global tooltip or chart.events). The
# held-guard makes the document mouseup listener a no-op for a destroyed chart.
_HEAT_PRESS_TOOLTIP_JS = (
    "function(){var c=this;if(!c.tooltip)return;"
    "var orig=c.tooltip.refresh.bind(c.tooltip),held=false;"
    "c.tooltip.refresh=function(p){if(held)orig(p);};"
    "c.container.addEventListener('mousedown',function(ev){"
    "if(ev.button!==0)return;held=true;"
    "c.pointer.runPointActions(c.pointer.normalize(ev));});"
    "document.addEventListener('mouseup',function(){"
    "if(held){held=false;if(c.tooltip)c.tooltip.hide(0);}});}"
)


# Shared crosshair spanning BOTH panels. Installed once on the chart row (matched by
# the .gamma-xhair-row hook class); it appends two absolutely-positioned overlay
# lines and, on mousemove over either chart's plot area, draws a HORIZONTAL strike
# line across the WHOLE row (so the same strike is marked on the bars AND the heatmap
# — the alignment payoff) plus a VERTICAL cursor line at the pointer within the
# hovered panel's plot band. pointer-events:none so it never blocks the charts'
# own tooltips (incl. the heatmap press-and-hold). MT/MB match _PLOT_MARGIN_* so the
# plot band is located correctly; querying .highcharts-container live on each move
# survives chart recreation. Idempotent via the row._xhair latch.
_CROSSHAIR_JS = (
    "(()=>{const row=document.querySelector('.gamma-xhair-row');"
    "if(!row||row._xhair)return;row._xhair=true;"
    "const MT=%d,MB=%d;"
    "const mk=(css)=>{const d=document.createElement('div');"
    "d.style.cssText='position:absolute;pointer-events:none;display:none;z-index:6;'+css;"
    "row.appendChild(d);return d;};"
    "const h=mk('left:0;right:0;height:0;border-top:1px dashed rgba(245,245,245,0.6);');"
    "const v=mk('width:0;border-left:1px dashed rgba(245,245,245,0.6);');"
    "const hide=()=>{h.style.display='none';v.style.display='none';};"
    "row.addEventListener('mousemove',(e)=>{"
    "const rr=row.getBoundingClientRect();let hit=null;"
    "row.querySelectorAll('.highcharts-container').forEach((c)=>{const r=c.getBoundingClientRect();"
    "if(e.clientX>=r.left&&e.clientX<=r.right&&e.clientY>=r.top&&e.clientY<=r.bottom)hit=r;});"
    "if(!hit){hide();return;}const top=hit.top+MT,bot=hit.bottom-MB;"
    "if(e.clientY<top||e.clientY>bot){hide();return;}"
    "h.style.top=(e.clientY-rr.top)+'px';h.style.display='block';"
    "v.style.left=(e.clientX-rr.left)+'px';v.style.top=(top-rr.top)+'px';"
    "v.style.height=(bot-top)+'px';v.style.display='block';});"
    "row.addEventListener('mouseleave',hide);})();"
) % (_PLOT_MARGIN_TOP, _PLOT_MARGIN_BOTTOM)


def _heat_init_fig(height=680):
    """Initial (empty) heatmap element options + the press-and-hold-tooltip load hook.

    The heatmap element is persistent (created once, updated in place), and
    ``chart.events.load`` only fires at creation — so the hook must be present on
    the element's FIRST figure, not added later by heatmap_figure."""
    fig = _base_chart("heatmap", height)
    fig["title"] = {"text": None}
    fig["series"] = []
    # A colorAxis MUST be present when the heatmap element is CREATED: Highcharts 12.4
    # won't bind a colorAxis added later via chart.update(), so a heatmap series pushed
    # into a colorAxis-less chart renders nothing (no image / no cells). The persistent
    # heat element is created from this fig and updated in place, so seed the colorAxis
    # here (min/max come later from heatmap_figure's data).
    fig["colorAxis"] = _coloraxis(None)
    fig["tooltip"] = {"enabled": True}      # needed so chart.tooltip exists for press
    fig["chart"]["events"] = {":load": _HEAT_PRESS_TOOLTIP_JS}
    return fig


def _empty_fig(height=680):
    """Minimal dark-themed empty Highcharts options for first paint / hidden state."""
    fig = _base_chart("bar", height)
    fig["title"] = {"text": None}
    fig["series"] = []
    return fig


def _set_figure(element, fig):
    """Update a persistent ``ui.highchart`` in place (Highcharts diffs the new
    options internally → no canvas teardown, no flicker), mirroring the old
    Plotly ``update_figure`` contract."""
    element.options = fig
    element.update()


# (``EXPLAIN_CSS`` lived here until 2026-09-20 and was DEAD: the in-app Explain
# DIALOG is long gone, and ``/options/explain`` serves the payload's own HTML as
# a standalone ``HTMLResponse`` — a separate document, with its own <style>, that
# a ``ui.add_css`` on this page could never reach.)


# The Flow view is drawn by ``flow_panels.divergence_panel`` (an SVG console
# panel), not by a Highcharts figure — see that module's docstring for why. The
# old ``flow_figure`` and its FLOW_PRICE/FLOW_CALL/FLOW_PUT palette are gone with
# it; the summary line below survives because it feeds the shared status strip.


def _flow_num(v):
    return v if isinstance(v, (int, float)) else None


def flow_summary_text(rows):
    """One-line status for the Flow view header."""
    rows = rows or []
    if not rows:
        return "No flow data yet for this session (collected going forward)."
    last = rows[-1]
    cp, pp = _flow_num(last.get("call_prem")), _flow_num(last.get("put_prem"))
    if cp is None or pp is None:
        return ("Premium not collected yet for this session — populates going "
                "forward (price + volume shown).")
    cv, pv = int(last.get("call_vol") or 0), int(last.get("put_vol") or 0)
    return (f"Today: call ${cp / 1e6:,.2f}M · put ${pp / 1e6:,.2f}M premium · "
            f"net ${(cp - pp) / 1e6:+,.2f}M · {cv:,} call / {pv:,} put contracts")


# ── Net Prem view ───────────────────────────────────────────────────────────
# Intraday net premium (call $ − put $, each the day's volume at the current
# mark) for any combination of ~28 symbols, from ``cache:options:net_premium``.
#
# The group table comes from ``config/symbols.toml`` via ``shared.symbols`` - the
# SAME file ``services/options_svc/net_premium.GROUPS`` reads. It used to be a
# deliberate byte-copy of that constant, because Tier 1 may not import
# ``services.*`` and tests were the only thing keeping the two in step. Reading a
# config FILE is not a services import, and ``theme.toml`` is the standing
# precedent for Tier 1 doing exactly this, so the duplication is gone rather than
# merely policed. The COLOUR table below stays here: it is presentation, and
# nothing outside this page needs it.
#
# Everything here is TOTAL over the payload. ``NetPremiumSnapshot.series`` is typed
# as a bare ``dict``, so ``{'SPY': 'notalist'}``, ``{'SPY': [[1]]}``, ``{'SPY': [None]}``
# and ``{'SPY': [[1, 'x', 'y']]}`` all pass validation and can really arrive here.
# Positional row access is PARTIAL — unlike the ``.get()`` reads the matrix page uses,
# a bare ``row[1]`` raises IndexError and 500s the WHOLE Dealer Positioning page. So a
# malformed row skips that point, a malformed symbol skips that series, and the rest
# of the chart still renders.
#
# Shape note: JSON round-trip is not identity. Tuples arrive as LISTS and dict keys
# as STRINGS, so the page always sees ``list`` rows keyed by ``str`` — which is what
# makes positional access viable at all. Nothing below may assume tuples.
NET_PREM_GROUPS = _symbols.netprem_groups()

# One fixed colour per symbol — keyed by SYMBOL, never by position in the
# selection, so a line keeps its colour whether you plot 2 names or 20 (a
# palette-by-index would recolour every line each time you tick a checkbox).
# Mutually distinct + covering every group member; both pinned by tests.
NET_PREM_COLORS = {
    "$SPX": "#f5f5f5", "$NDX": "#8ab4ff", "BIG10": "#ffd166", "SPY": "#4dd0e1",
    "QQQ": "#b388ff", "IWM": "#ff8a65", "DIA": "#9ccc65",
    "XLB": "#a1887f", "XLC": "#4fc3f7", "XLE": "#ffb74d", "XLF": "#66bb6a",
    "XLI": "#90a4ae", "XLK": "#7986cb", "XLP": "#f06292", "XLRE": "#26a69a",
    "XLU": "#dce775", "XLV": "#ce93d8", "XLY": "#ff8a80",
    "NVDA": "#76ff03", "AVGO": "#ff5252", "AAPL": "#eeeeee", "META": "#448aff",
    "MSFT": "#00e5ff", "TSLA": "#ff4081", "PLTR": "#ffab40", "AMZN": "#ffd54f",
    "GOOGL": "#69f0ae", "AMD": "#e57373",
}
NET_PREM_FALLBACK = "#9e9e9e"
NET_PREM_MODES = {"dollars": "Dollars ($M)", "skew": "Skew %"}

_NP_CT = ZoneInfo("America/Chicago")
# The service's GEX collection window + a staleness bound at 2× its 1-min publish
# cadence. Only INSIDE this window is a stale publish evidence of a failure — see
# net_prem_status_text.
#
# Read from ``shared.market_calendar`` (backed by ``config/sessions.toml``), which
# is what options_svc's scheduler now gates on too — so the two CANNOT drift. This
# used to be a hand-copied ``(8, 0), (15, 20)`` literal pinned by an AST test that
# re-parsed the service file; the start had already moved once (08:30 → 08:00).
# Importing ``shared.*`` is allowed under the 3-tier rule (only ``services.*`` is
# off limits to the webgui).
_np_open_t, _np_close_t = _mc.window_bounds("collection")
_NP_WINDOW_OPEN = (_np_open_t.hour, _np_open_t.minute)
_NP_WINDOW_CLOSE = (_np_close_t.hour, _np_close_t.minute)
_NP_STALE_SEC = 120


def net_prem_symbols():
    """Every symbol the Net Prem view can plot, in group order (a flat list)."""
    out = []
    for group in NET_PREM_GROUPS:
        for sym in group["symbols"]:
            if sym not in out:
                out.append(sym)
    return out


# Membership set for the selection guard — see _np_selected.
_NET_PREM_KNOWN = frozenset(net_prem_symbols())


def net_prem_group_symbols(group_key):
    """The symbols belonging to one group, or ``[]`` for an unknown key.

    Backs the "Only this group" button, which is the single place the group tab
    is allowed to change what is PLOTTED rather than merely what is visible.
    Total over junk so a persisted group key that no longer exists degrades to
    "no group" instead of raising."""
    for group in NET_PREM_GROUPS:
        if group["key"] == group_key:
            return list(group["symbols"])
    return []


def net_prem_only_group(selected, group_key):
    """``selected`` reduced to the symbols of ``group_key``, order preserved.

    Backs the "Only this group" button. It KEEPS that group's existing ticks
    rather than selecting the whole group, so the button is a narrowing — the
    chart can only lose lines by pressing it, never gain ones you didn't ask
    for. Unknown group → ``[]`` (see net_prem_group_symbols)."""
    active = set(net_prem_group_symbols(group_key))
    return [s for s in _np_selected(selected) if s in active]


def net_prem_with_group(selected, group_key):
    """``selected`` plus every symbol of ``group_key``, in group order.

    Backs "Select all", which is scoped to the ACTIVE group rather than all 28:
    the tick-boxes on screen ARE that group, so ticking a hidden 28 would put
    lines on the chart whose source the reader cannot see. Other groups' ticks
    survive — pair it with "Only this group" to get exactly one whole group."""
    keep = set(_np_selected(selected)) | set(net_prem_group_symbols(group_key))
    return [s for s in net_prem_symbols() if s in keep]


def net_prem_color(symbol):
    """The fixed line colour for a symbol; grey for anything unrecognised."""
    return NET_PREM_COLORS.get(symbol, NET_PREM_FALLBACK)


def _np_num(value):
    """A finite float, or None.

    Rejects bools (``True`` is an ``int`` in Python, so an unguarded flag would
    read as a premium of 1.0) and nan/inf, which Highcharts renders as a hole in
    the line rather than an obvious error.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def _np_pair(row):
    """``(call, put)`` from a ``[ts, call_prem, put_prem]`` row, or None.

    Indexing is wrapped rather than type-gated so anything that indexes like the
    published row works, while ``None``, truncated rows, mappings, strings and
    bare numbers all degrade to None instead of raising.
    """
    try:
        call, put = _np_num(row[1]), _np_num(row[2])
    except (TypeError, IndexError, KeyError):
        return None
    if call is None or put is None:
        return None
    return call, put


def net_prem_value(row, mode="dollars"):
    """The plotted value for one ``[ts, call_prem, put_prem]`` row.

    ``dollars`` → net premium in $M (call − put). ``skew`` → the signed share of
    the session's total premium (as stored) that the net represents, as a percent —
    which is what makes a $30M index line comparable with a $2M sector one.

    Skew returns None when nothing traded either side: there is no ratio to
    report (and no divide-by-zero). A genuine ``(0, 0)`` therefore plots as 0.0
    in dollars but is simply absent in skew — the same distinction the service's
    ``_project`` preserves upstream. An unknown mode degrades to dollars.
    """
    pair = _np_pair(row)
    if pair is None:
        return None
    call, put = pair
    if mode == "skew":
        total = call + put
        if total <= 0:
            return None
        return (call - put) / total * 100.0
    return (call - put) / 1e6


def _np_rows(series, symbol):
    """``[(ts, row), …]`` ts-ascending for one symbol; ``[]`` when it has nothing.

    A symbol whose payload is not a readable list of rows yields ``[]`` — one bad
    symbol must never take the rest of the chart down with it.
    """
    if not isinstance(series, dict):
        return []
    rows = series.get(symbol)
    if not isinstance(rows, (list, tuple)):
        return []
    out = []
    for row in rows:
        try:
            ts = _np_num(row[0])
        except (TypeError, IndexError, KeyError):
            continue
        if ts is None or _np_pair(row) is None:
            continue
        out.append((ts, row))
    out.sort(key=lambda pair: pair[0])   # Highcharts line data must be x-ascending
    return out


def _np_selected(symbols):
    """The selection deduped, in the caller's order, restricted to KNOWN symbols.

    The two filters are both load-bearing, because the selection is **persisted**
    to ``webgui/data/settings.json`` — a tracked, hand-editable file with no type
    validation on read — so it is untrusted input, not something the checkbox UI
    fully controls:

    - **non-``str`` entries are dropped**, or a hand-edited ``[123]`` reaches
      ``", ".join(missing)`` and raises TypeError, 500-ing the whole page;
    - **unknown symbols are dropped**, so a stale saved ticker (one since removed
      from ``NET_PREM_GROUPS``) cannot raise ValueError in the caller's
      ``key=order.index`` sort. It is also unplottable by definition — the groups
      ARE this view's universe.

    Guarding here rather than at each use site means every downstream builder can
    assume the selection is a clean subset of ``net_prem_symbols()``.
    """
    out = []
    for sym in symbols or ():
        if isinstance(sym, str) and sym in _NET_PREM_KNOWN and sym not in out:
            out.append(sym)
    return out


def _np_latest(series, symbols, mode):
    """``{symbol: last reportable value}`` over an ALREADY-selected symbol list.

    The single definition of "this symbol has something to show in this mode",
    shared by ``net_prem_missing`` and ``net_prem_summary_text`` so the header
    cannot contradict the chart.
    """
    out = {}
    for sym in symbols:
        for _ts, row in reversed(_np_rows(series, sym)):
            value = net_prem_value(row, mode)
            if value is not None:
                out[sym] = value
                break
    return out


def net_prem_missing(series, symbols, mode="dollars"):
    """The selected symbols with nothing to plot in ``mode``, in selection order.

    The service OMITS a symbol entirely when it collected nothing, so naming them
    is the only way the UI can say "no data yet" instead of leaving the reader to
    wonder about an absent line. A present-but-malformed payload counts as
    missing too: same user-visible outcome — nothing to plot.

    **Mode-aware on purpose.** A symbol whose only rows are ``(0, 0)`` has
    perfectly parseable data yet draws NO line in skew mode (there is no ratio to
    report), so a mode-blind answer would call it present while the chart showed
    nothing. "Missing" here means exactly what the chart does.
    """
    mode = mode if mode in NET_PREM_MODES else "dollars"
    picked = _np_selected(symbols)
    latest = _np_latest(series, picked, mode)
    return [sym for sym in picked if sym not in latest]


# The Net Prem view is drawn by ``flow_panels.field_panel`` (an SVG console
# panel), not by a Highcharts figure. ``net_prem_figure`` is gone with it; the
# readers it stood on (``_np_selected`` / ``_np_rows`` / ``net_prem_value``) are
# unchanged and now feed the panel directly, so the data path is the same one
# the old chart used and its tests still cover it.


def _np_fmt(value, mode):
    """A reading in its mode: ``+$4.00M`` / ``-80.00%`` (sign leads, so it
    reads as a direction rather than as ``$-4.00M``)."""
    sign = "+" if value >= 0 else "-"
    if mode == "skew":
        return f"{sign}{abs(value):,.2f}%"
    return f"{sign}${abs(value):,.2f}M"


def _np_lead_label(value, high):
    """The adjective for an extreme reading, never contradicting its own sign.

    "most call-led" is nonsense on a NEGATIVE net: when the whole selection is
    put-led, the top of the range is merely the *least* put-led of them. Reading
    "most call-led SPY -$4.0M" beside "most put-led QQQ -$8.0M" would look to a
    trader like the header disagreeing with itself.
    """
    if high:
        return "most call-led" if value >= 0 else "least put-led"
    return "most put-led" if value < 0 else "least call-led"


def net_prem_summary_text(series, symbols, mode="dollars"):
    """One-line header for the Net Prem view: how many symbols are plotted, the
    current extreme on each side, and any selected names with no data yet.

    Each symbol's reading is its LAST reportable point, so the line answers
    "where does the money sit right now" rather than describing the whole day.
    Shares ``net_prem_missing``'s definition of missing, so the header can never
    name a symbol the chart is actually drawing (or vice versa).
    """
    mode = mode if mode in NET_PREM_MODES else "dollars"
    picked = _np_selected(symbols)
    if not picked:
        return "Select symbols to plot intraday net premium (call $ − put $)."

    latest = _np_latest(series, picked, mode)
    missing = net_prem_missing(series, picked, mode)
    tail = f" · no data yet: {', '.join(missing)}" if missing else ""

    n = len(latest)
    if not n:
        return (f"0 of {len(picked)} selected symbols plotted{tail} "
                f"(collected going forward).")
    parts = [f"{n} symbol{'' if n == 1 else 's'} plotted"]
    top = max(latest, key=lambda s: latest[s])
    bottom = min(latest, key=lambda s: latest[s])
    if top == bottom:                       # one symbol — no two extremes to name
        parts.append(f"{top} {_np_fmt(latest[top], mode)}")
    else:
        parts.append(f"{_np_lead_label(latest[top], True)} {top} "
                     f"{_np_fmt(latest[top], mode)}")
        parts.append(f"{_np_lead_label(latest[bottom], False)} {bottom} "
                     f"{_np_fmt(latest[bottom], mode)}")
    return " · ".join(parts) + tail


def _np_parse_ts(iso):
    """A UTC-aware datetime from the payload's ISO ``ts``; None if unparseable."""
    import datetime as dt
    if not isinstance(iso, str) or not iso:
        return None
    try:
        when = dt.datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.tzinfo else when.replace(tzinfo=dt.timezone.utc)


def _np_in_window(now):
    """True when ``now`` falls inside the service's 08:00–15:20 CT collection
    window on a trading day — the only time a stale publish means a failure.

    Weekend + NYSE-holiday gated (reusing ``alerts``' calendar, which the whole
    app already shares) so a quiet Saturday or a Thanksgiving cannot be reported
    as a broken publisher. Imported inside the function: ``alerts`` imports
    ``pages.options.scanner``, so keeping it off this module's import line avoids
    coupling the Gamma page's import order to it.
    """
    import alerts
    ct = now.astimezone(_NP_CT)
    if ct.weekday() >= 5 or alerts.is_market_holiday(ct.date()):
        return False
    return _NP_WINDOW_OPEN <= (ct.hour, ct.minute) < _NP_WINDOW_CLOSE


def net_prem_status_text(payload, now=None):
    """Status line for the Net Prem view, separating the three service outcomes
    the page otherwise cannot tell apart.

    ``publish_net_premium`` ends three ways: a valid publish; a contract-validation
    failure; an outer failure. The latter two are LOGGED, not cached — so from
    here they look exactly like "collection has not started yet": a stale or absent
    key. Eleven sector lines will legitimately be empty for a while after ship, so
    "the service is broken" must not be indistinguishable from "nothing collected".
    The payload's own ``ts`` (already in the contract, already validated) separates
    them:

    - absent payload  → never published (service down, or first boot)
    - fresh ts, empty series → published fine, nothing collected yet
    - ts older than ~2 min while INSIDE the 08:00–15:20 CT collection window on a
      trading day → the publisher is failing

    A stale ``ts`` OUTSIDE that window is deliberately NOT flagged: off-hours the
    key legitimately holds the last tick of the session, which is correct
    persistence for this view and matches how the heatmap and Flow views behave.
    Flagging it would cry wolf every evening and all weekend.

    ``now`` is a parameter rather than read from the clock so this stays PURE and
    testable; the page supplies it.
    """
    import datetime as dt
    # isinstance, not `payload or {}`: a non-dict payload would otherwise survive
    # the guard and blow up on the first .get() — total intent, carried through.
    p = payload if isinstance(payload, dict) else {}
    if not p:
        # Neutral about the cause: an absent key means EITHER the options service
        # never published OR Memurai is down, and this branch cannot tell which.
        return ("Net premium has never been published — check the options "
                "service and Memurai on /status")

    now = now or dt.datetime.now(dt.timezone.utc)
    if now.tzinfo is None:                       # never crash on a naive caller
        now = now.replace(tzinfo=dt.timezone.utc)
    raw = p.get("series")
    n = len(raw) if isinstance(raw, dict) else 0
    when = _np_parse_ts(p.get("ts"))
    age = (now - when).total_seconds() if when is not None else None

    parts = []
    if p.get("session_date"):
        parts.append(f"session {p['session_date']}")
    # "collected", not a bare count: the summary line beside this one says
    # "N symbols plotted" (the SELECTION), so an unqualified "27 symbols" here
    # reads as a contradiction rather than as the published universe.
    parts.append(f"{n} collected")
    if when is not None:
        parts.append("updated "
                     + _fmt.clock(when.astimezone(_NP_CT)))
    text = " · ".join(parts)

    if age is not None and age > _NP_STALE_SEC and _np_in_window(now):
        text += (f" · STALE — nothing published for {int(age // 60)} min inside "
                 "the collection window; check the options service")
    elif n == 0 and not p.get("error"):
        text += " · not collected yet (fills from the next 1-min poll)"
    if p.get("error"):
        # Rendered VERBATIM, never matched on — the house pattern
        # (matrix.status_text): these strings are user-facing UI copy.
        text += f" · {p['error']}"
    return text


def summary_text(summary, view):
    # Spot (already the on-chart spot line) and strike-count (a data-loaded indicator
    # only) were dropped as low-value; net + flip are the actual reads.
    s = summary or {}
    parts = [f"{view}"]
    if s.get("net_total") is not None:
        parts.append(f"net {s['net_total']:,.0f}")
    if s.get("flip") is not None:
        parts.append(f"flip {_fmt.price(s['flip'])}")
    return "  ·  ".join(parts)


def dex_hedge_suffix(hedge):
    """0-DTE hedge-pressure summary suffix for the Delta view, folded into the
    bottom-right status strip so DEX has no separate tiles row. Returns the n/a note
    when the nearest expiry isn't 0-DTE."""
    h = hedge or {}
    hp = h.get("hedge_pressure")
    if hp is None:
        return "hedge n/a (nearest expiry not 0-DTE)"
    return (f"Net Δ {h.get('net_delta_0dte') or 0:,.0f}  ·  "
            f"proj close {h.get('projected_net_delta_close') or 0:,.0f}  ·  "
            f"hedge {hp:,.0f}")


# view name -> (tuple index from calc_all_from_chain, engine view string)
_VIEWS = {"GEX": (0, "gex"), "Charm": (1, "charm"), "DEX": (2, "dex"), "Vanna": (3, "vanna")}

# The TWO PAGES these views are split between (2026-12-05, the owner's ask):
# Dealer Positioning keeps the four Greeks, and Net Premium & Flow takes the
# options-flow views and Open Interest. Net Prem sits beside Flow -- the two
# options-FLOW views (Flow is one symbol's call/put premium over the session;
# Net Prem is the net of that across many symbols at once). One render draws both
# pages (``render(family=...)``), so neither can drift from the other.
FAMILIES = {"dealer": list(_VIEWS), "flow": ["Net Prem", "Flow", _oi.VIEW]}
FAMILY_ROUTE = {"dealer": "/options/gamma", "flow": "/options/net-premium-flow"}
# Each family's page header: the page the rail row opened, not the page the
# views came from.
FAMILY_TITLE = {"dealer": screen_names.name("/options/gamma"),
                "flow": screen_names.name("/options/net-premium-flow")}
# Every view this module draws, whichever page shows it.
_VIEW_ORDER = FAMILIES["dealer"] + FAMILIES["flow"]


def tour_mark(element, family, dealer=None, flow=None):
    """Mark ``element`` for this page's tour (``webgui/tours.py``; an invisible
    ``data-tour`` attribute). One render draws two pages with a tour each, so a
    call names both keys, written out in full where ``test_tours`` can read
    them: ``dealer`` for Dealer Positioning, ``flow`` for Net Premium & Flow.
    ``None`` leaves the part unmarked on that page. Returns the element, so it
    wraps a builder in place."""
    key = flow if family == "flow" else dealer
    return kit.tour_mark(element, key) if key else element


def family_of(view) -> str:
    """The page a view belongs to: ``"flow"`` or ``"dealer"`` (anything else)."""
    return "flow" if view in FAMILIES["flow"] else "dealer"


def _resolve_view(view):
    """A pinned view name, or the page's default.

    Total on purpose: an unknown name falls back to GEX rather than raising, so
    a bad pin degrades to the normal page instead of a 500 on a public origin.
    Callers that care assert against _VIEW_ORDER themselves."""
    return view if view in _VIEW_ORDER else "GEX"


# ── one address per subtab (``/options/gamma?tab=flow``) ────────────────────
# NOT the ``?view=`` pin: a pin is a public screen (no picker, no commands),
# while ``?tab=`` only picks which subtab the PRIVATE page opens on, and the
# page rewrites it as the reader clicks so the address bar always names the
# subtab on screen. The slug is the strip's own word, so the URL reads what the
# tab reads: GEX is ``gamma``, DEX is ``delta``, Net Prem is ``net-prem``.

def tab_slug(view) -> str:
    """The ``?tab=`` value that opens ``view``."""
    return _TAB_SLUGS.get(view) or _view_label(view).lower().replace(" ", "-")


def view_for_tab(tab, public=False, family=None):
    """The view a ``?tab=`` value names, or ``None`` for an absent or unknown one.

    ``family`` limits the search to one page's views; ``None`` searches every
    view, which is how an old Dealer Positioning address finds where its tab went.

    Total, like ``_resolve_view``: the value is a stranger's string, and it
    reaches nothing but this lookup. The slug and the engine key both match,
    case-insensitively (``flow``, ``Flow``, ``gex``, ``gamma``)."""
    if not isinstance(tab, str):
        return None
    want = tab.strip().lower()
    for v in view_order(public, family):
        if want in (tab_slug(v), v.lower()):
            return v
    return None


def tab_url_js(view) -> str:
    """The script that names ``view`` in the address bar without a reload.

    ``replaceState``, not ``pushState``: nothing here listens for Back, so a
    pushed entry would leave the address and the subtab on screen disagreeing
    after one press. Every other query parameter is kept."""
    return ("(() => { const u = new URL(window.location.href); "
            f"u.searchParams.set('tab', {json.dumps(tab_slug(view))}); "
            "window.history.replaceState(window.history.state, '', u); })()")


def first_view(view, tab, public=False, family="dealer") -> str:
    """The subtab a render opens on: the pin if there is one, else what
    ``?tab=`` names among this page's views, else the page's first view. ``tab``
    is NOT a pin -- a pinned render has no picker, so it ignores ``tab``."""
    if not shows_view_picker(view):
        return _resolve_view(view)
    return view_for_tab(tab, public, family) or view_order(public, family)[0]


def wire_view_tabs(tabs, on_change, view, public=False) -> None:
    """Register the page's view-change handler, then keep the address bar
    naming the subtab on screen (``/options/gamma?tab=flow``), so a copied or
    bookmarked URL reopens that subtab.

    The address follows on the private page only: the public /gamma route
    takes no ``tab``, and a pinned render has no picker to follow."""
    from nicegui import ui
    tabs.on_value_change(on_change)
    if public or not shows_view_picker(view):
        return

    @guard
    def _name_tab_in_url(_e):
        ui.run_javascript(tab_url_js(tabs.value))

    tabs.on_value_change(_name_tab_in_url)


def shows_view_picker(view) -> bool:
    """Whether to BUILD the view-picker subtabs.

    A pinned view means a public live screen, and those screens show one view and
    say so in their own title — "Premium Divergence", not "Dealer Positioning
    parked on Flow". A picker there would offer views the service deliberately
    publishes no history for (see options_svc ``PUBLISHED_GAMMA_HISTORY_VIEWS``),
    so clicking one would draw an empty heatmap.

    Gated on the pin rather than on the slot: the live shell has no
    ``subtab_slot`` either, but "the slot is absent" means "mount it inline", not
    "do not build it" — the page already falls back inline for exactly that."""
    return view is None


def may_enqueue(symbol, view, public=False) -> bool:
    """Whether this render may put ANY command on ``cmd:options``.

    This page can send four, and every one of them spends something the owner
    pays for:

    * ``gamma_refresh`` — a Schwab option-chain fetch + a full engine pass;
    * ``gamma_explain`` — a standalone infographic build;
    * ``gamma_analyze`` — a **paid Claude API call**;
    * ``gamma_history`` — a server-side report build off stored briefings.

    EITHER pin means a public screen, so none of them may be sent: on
    live.neuralstrike.co the page is unauthenticated, and each of those becomes
    an open tap that any anonymous visitor can hold down. A pinned SYMBOL with no
    pinned view is public too — it would act on a symbol the visitor cannot even
    change.

    Gated on the PIN, not on a read-only bus flag. The live process installs a
    read-only bus client, which is the backstop that makes an enqueue impossible;
    this gate is the design — a button that cannot work must not be drawn, and
    relying on the backstop alone would mean a raised exception per click. Both,
    not either.

    The screens stay current regardless: options_svc republishes the per-symbol
    keys on its own collection cadence, and the page's version-poll repaints.

    ``public=True`` is the public Gamma page (live.neuralstrike.co/gamma): no
    pin at all, and still no command -- its one write is
    ``bus_client.request_public_gamma``, on a stream of its own."""
    return not public and symbol is None and view is None


def reads_snapshot(view) -> bool:
    """Whether this render ever draws from the gamma SNAPSHOT cache.

    Six of the seven views paint from it. Net Prem does not: it is symbol-
    INDEPENDENT, and ``_render_view`` handles it in a branch that returns BEFORE
    the snapshot is read, off its own ``options:net_premium`` key. So the one
    render that needs no snapshot is the one PINNED to Net Prem — with no picker
    built there is no other view to reach.

    It matters because that screen pins no symbol, so ``snapshot_view(None)``
    resolves to ``options:gamma`` — the PRIVATE page's shared slot, holding
    whatever the owner last looked at. The public screen draws nothing from it,
    and a public process has no business polling it every two seconds and
    deserializing the owner's snapshot every minute to throw it away.

    An UNPINNED view keeps the picker, so the reader can reach a view that does
    need it; an unknown pin resolves to GEX, which needs it too."""
    return shows_view_picker(view) or _resolve_view(view) != "Net Prem"


# Auto briefings: the $SPX/SPY/QQQ Analyze the options service auto-generates at
# premarket / ~18 min after open / midday / close, folded into a single dropdown
# to save a header row. Each item opens that slot's briefing in a new tab (the
# slot key is separate from the ad-hoc Analyze key, so these never auto-open). An
# item is **highlighted** only when its slot's data is from TODAY (CT); prior-day
# data (e.g. over the weekend) stays dim — see _sync_sched_btns. Clickable
# whenever data exists; disabled when a slot has never run.
#
# The four auto-briefing slots, in header order: (cache-view suffix, menu label).
# Module level because ``polled_views`` and the menu builder must not drift —
# a slot in one and not the other is either a dead probe or a button whose
# highlight never updates.
_SCHED_SLOTS = (("premarket", "Premarket"), ("open", "Open"),
                ("midday", "Midday"), ("close", "EOD recap"))
_SCHED_HL = "bg-[#2563eb] text-white opacity-100"  # today's briefing is ready
_SCHED_DIM = "opacity-40"                           # prior-day data, or none yet


def sync_sched_buttons(btns, views, sched_state, titles, versions, read):
    """Highlight a briefing button ONLY when its slot's data is from TODAY (CT).

    Prior-day data (e.g. over the weekend) stays dim — and the un-highlighted
    buttons are dimmed further. Clickable whenever data exists; disabled when a
    slot has never run. The payload (for ``generated_at``) is read through
    ``read`` only when a slot's version changes; the today-vs-prior compare
    runs every tick, so a highlight also drops at midnight on a page left open
    across the rollover. ``btns``, ``views`` and ``titles`` are keyed by slot;
    ``sched_state`` is the page's own ``{slot: {"ver", "date", "applied"}}``.
    Moved out of ``render`` 2026-11-15 (see tests/test_render_size.py)."""
    today = _dt.datetime.now(ZoneInfo("America/Chicago")).date().isoformat()
    for s, b in btns.items():
        ver = versions.get(views[s])
        st = sched_state[s]
        if ver != st["ver"]:
            st["ver"] = ver
            ga = ((read(views[s]) or {}).get("generated_at") if ver else "") or ""
            st["date"] = ga[:10] if len(ga) >= 10 else None
        is_today = bool(ver) and st["date"] == today
        key = (bool(ver), is_today)
        if key == st["applied"]:
            continue  # no state change → don't re-push classes every tick
        st["applied"] = key
        _t = titles[s]
        if is_today:
            b.classes(remove=_SCHED_DIM, add=_SCHED_HL)
            b.tooltip(f"Open today's {_t} briefing")
        else:
            b.classes(remove=_SCHED_HL, add=_SCHED_DIM)
            b.tooltip(f"{_t} briefing — "
                      + ("prior day (not today's)" if ver else "not generated yet today"))
        b.set_enabled(bool(ver))

# Probed on EVERY render: the collector status strip and the symbol-independent
# Net Prem series are drawn by every screen, pinned or not.
_POLL_ALWAYS = ("options:gex_status", "options:net_premium")

# The four REPORT views. Each steers a watcher that opens a browser tab, or the
# History row — and none of those is built on a pinned render, so probing them
# there is a read of the owner's private output that can change nothing.
_POLL_REPORTS = ("options:gamma_explain", "options:gamma_analyze",
                 "options:gamma_briefings", "options:gamma_history")


def polled_views(symbol, view, public=False, family="dealer") -> list[str]:
    """Every cache view this render's 2 s version-poll probes.

    Pure, and the single source for the poll — so what a PUBLIC screen reaches
    into the owner's cache for is one readable list rather than an argument
    spread across a function body. A pinned screen probes a strict subset: no
    report views (it builds none of their controls) and, on Net Prem, not even a
    gamma snapshot (see :func:`reads_snapshot`).

    The PUBLIC page (``public=True``, ``symbol`` = the one on screen) probes
    the collector status, the hot-set status, that symbol's published snapshot
    and, on the page with a Net Prem tab (Net Premium & Flow), the net-premium
    view that tab draws, and nothing else: no reports."""
    if public:
        out = ["options:gex_status", _pg.STATUS_VIEW, snapshot_view(symbol)]
        if "Net Prem" in view_order(True, family):
            out.append("options:net_premium")
        return out
    out = list(_POLL_ALWAYS)
    if reads_snapshot(view):
        out.append(snapshot_view(symbol))
    if may_enqueue(symbol, view):
        out += [*_POLL_REPORTS,
                *(f"options:gamma_analyze_{s}" for s, _t in _SCHED_SLOTS)]
    return out


class _PinnedView:
    """Stand-in for the view picker on a screen whose view is PINNED.

    The picker is not built there, but ``view_toggle.value`` is read from a dozen
    places in ``render`` — every one of them asking "which view am I drawing?",
    which is exactly what this answers. ``on_value_change`` can never fire,
    because there is no control to change."""

    def __init__(self, value):
        self.value = value

    def on_value_change(self, _handler):
        return None


class _PinnedSymbol:
    """Stand-in for the symbol dropdown on a render that may send no command.

    Picking a symbol enqueues a ``gamma_refresh`` (``_on_symbol_change``), which
    makes the dropdown one of the controls ``may_enqueue`` governs. It would be a
    dead knob besides: a pinned render reads a cache key the pin fixes, so the
    page would keep drawing the pinned symbol whatever the box said — and "hide
    rather than leave a control that silently does nothing" is the standard the
    Bar-size picker and the Net Prem cluster already follow.

    Every remaining use is ``_current_symbol()`` asking "which symbol am I
    drawing?", which is what ``value`` answers. Seeded with the same
    ``_DEFAULT_SYMBOL`` the real select is, so the first paint is unchanged;
    ``_initial_load`` then sets it to the pin exactly as before."""

    def __init__(self, value):
        self.value = value
        self.options: list = []

    def set_visibility(self, _visible):
        return None

    def update(self):
        return None

    def on_value_change(self, _handler):
        return None


def chart_kind(fig):
    """Identity of a figure for the single full-width chart element.

    ``_set_chart`` updates the element IN PLACE when the kind is unchanged (the
    common flicker-free repaint) and RECREATES it when the kind changes, because
    Highcharts' ``update()`` MERGES options and leaks the previous figure's
    config through.

    Keying on ``chart.type`` alone is not enough. Flow and Net Prem are BOTH
    ``"line"`` charts, but Flow declares a LIST of three banded yAxes
    (``top``/``height`` of "0%"/"62%" and "68%"/"32%") while Net Prem declares a
    single unbanded dict. A merge drops that dict onto axis 0 and leaves axes 1
    and 2 alive, so Net Prem renders squeezed into the top 62% with two orphaned
    "Premium ($M)" / "Net premium ($M)" axes still painted. The axis TOPOLOGY is
    precisely the merge surface, so it belongs in the identity — and deriving the
    kind from the figure itself (rather than threading the view name in from the
    caller) means a future view can't regress this by forgetting an argument.

    The count is deliberately NOT part of the identity beyond list-vs-single: a
    Net Prem repaint changes its SERIES count as symbols are ticked, and tearing
    the element down on every checkbox would flash. Total over junk — it runs on
    every repaint, so a malformed figure must not 500 the page.
    """
    fig = fig if isinstance(fig, dict) else {}
    chart = fig.get("chart")
    ctype = chart.get("type") if isinstance(chart, dict) else None
    axes = fig.get("yAxis")
    # 0 = a single axis dict (or none); N = a list of N banded axes.
    return (ctype, len(axes) if isinstance(axes, list) else 0)


_DEFAULT_SYMBOL = "$SPX"
_FALLBACK_SYMBOLS = ["$SPX", "SPY", "QQQ"]


def symbol_options(cached):
    """Dropdown option list from the cached gamma_symbols view.

    ``cached`` is ``{"symbols":[...]}`` (or None when the bus is cold). Returns a
    list with ``$SPX`` guaranteed present and FIRST (so it's the default), order
    otherwise preserved. Cold/empty → the index-trio fallback."""
    syms = (cached or {}).get("symbols") if isinstance(cached, dict) else None
    if not syms:
        return list(_FALLBACK_SYMBOLS)
    ordered = [_DEFAULT_SYMBOL] + [s for s in syms if s != _DEFAULT_SYMBOL]
    out, seen = [], set()
    for s in ordered:
        if s not in seen:
            seen.add(s)
            out.append(s)
    return out


def snapshot_view(symbol=None) -> str:
    """The cache view this page reads its snapshot from.

    Bare, it is ``options:gamma`` — ONE symbol-agnostic slot holding whatever the
    private app last looked at, which is exactly right for the page whose dropdown
    put it there.

    With a PINNED symbol it is that symbol's own published view. A public screen
    labelled "$SPX" reading the shared slot would render whatever someone last
    selected in the app, and the SPY/QQQ screens would render $SPX — honest, since
    the panels label themselves from the payload, but not the screen that was
    asked for. The service publishes the pinned symbols additively
    (``handlers.PUBLISHED_GAMMA_SYMBOLS``); a symbol it does not publish simply
    reads a key nobody writes, which is the page's existing "no snapshot yet"
    state rather than another symbol's data.
    """
    if not symbol:
        return "options:gamma"
    return f"options:gamma_pub:{str(symbol).strip().upper()}"


def stamp_view(symbol=None, view=None) -> str:
    """The cache view behind the header's "Updated" stamp.

    The key this render actually DRAWS from — :func:`snapshot_view` for six of
    the seven views. The seventh, a screen PINNED to Net Prem, pins no symbol,
    so ``snapshot_view(None)`` would resolve to ``options:gamma``: the PRIVATE
    page's shared slot. Stamping that on a public screen would report the age of
    a key nothing on screen comes from, and make the public process read the
    owner's snapshot to produce it. That render stamps the key it really reads.

    ⚠ On the PRIVATE page the stamp is fixed at page build while the view picker
    is not, so switching to Net Prem there leaves the gamma snapshot's age on
    screen. Accepted: six of the seven views ARE the snapshot's, and the
    alternative — ``kit.header`` takes one view — is no stamp on any of them.
    """
    return (snapshot_view(symbol) if reads_snapshot(view)
            else "options:net_premium")


def history_key(view, symbol=None) -> str:
    """Cache view holding one Gamma view's intraday history rows.

    Each view's history is its OWN key rather than a field of the gamma snapshot:
    measured in prod the four blobs were ~1.1 MB EACH against ~400 KB for the rest
    of the payload, and this page draws one view at a time (2026-08-20).

    ``symbol`` follows :func:`snapshot_view` — the published keys are per symbol
    as well as per view, because one slot per view cannot hold three symbols at
    once. The symbol stays INSIDE the payload either way, so ``history_rows``
    still refuses a mismatch.
    """
    v = str(view).lower()
    if not symbol:
        return f"options:gamma_hist_{v}"
    return f"options:gamma_pub_hist_{str(symbol).strip().upper()}_{v}"


def history_rows(payload, symbol):
    """Rows out of a history payload, but ONLY if they belong to ``symbol``.

    The snapshot and the history keys are separate writes, so a reader can pair a
    new snapshot with an older history. Inside one symbol that is harmless -- the
    rows are append-only for the session -- but across symbols it would draw one
    symbol's heatmap beneath another's bars, so the stamp is checked and a
    mismatch reads as "no history yet". ``symbol=None`` (before the first snapshot
    lands) accepts whatever is there. Junk-tolerant; never raises.
    """
    if not isinstance(payload, dict):
        return []
    rows = payload.get("rows")
    if not isinstance(rows, list):
        return []
    if symbol:
        stamped = payload.get("symbol")
        if not stamped or str(stamped).upper() != str(symbol).upper():
            return []
    return rows


def history_forward(payload, symbol):
    """The view's projected afternoon out of a history payload, or None.

    It rides in the SAME payload as the rows and is checked against ``symbol`` the
    same way (``history_rows``), so a band can never be drawn beside another
    symbol's rows. Junk-tolerant; never raises."""
    if not isinstance(payload, dict):
        return None
    if symbol:
        stamped = payload.get("symbol")
        if not stamped or str(stamped).upper() != str(symbol).upper():
            return None
    band = payload.get("forward")
    return band if isinstance(band, dict) else None


def history_dates(cached):
    """Distinct briefing dates (newest first) from the cached gamma_briefings index.

    ``cached`` is ``{"briefings":[{date, slot, …}, …]}`` (metadata, already newest
    first) or None. Used to populate the history-picker date dropdown."""
    briefings = (cached or {}).get("briefings") if isinstance(cached, dict) else None
    out, seen = [], set()
    for b in (briefings or []):
        d = (b or {}).get("date")
        if d and d not in seen:
            seen.add(d)
            out.append(d)
    return out


# ── the two no-data lines ──────────────────────────────────────────────────
# A PINNED (public) screen builds no Symbol box and no Refresh button — see
# may_enqueue — so the private page's advice names two controls that are not
# there. PURE, so the wording is testable without a browser.

def no_snapshot_text(can_refresh: bool) -> str:
    """Nothing cached for the symbol on screen.

    On the private page that is something the reader can act on. On a published
    screen it is simply the options feed not having written this session's key,
    which is the app's ONE sentence for that (``pages/copy.py``)."""
    return ("Fetch a symbol… (no snapshot yet)." if can_refresh
            else _copy.WAITING_OPTIONS)


def no_spot_text(symbol, can_refresh: bool) -> str:
    """A snapshot with no usable underlying price (market closed, sparse chain).

    The SYMBOL survives on both origins — which symbol has no price is the whole
    content of the line; only the advice, which names a button, drops."""
    base = f"No spot price for {symbol} yet (market closed or sparse data)"
    if can_refresh:
        return f"{base} — try Refresh during market hours."
    return f"{base}."


def no_greeks_text(symbol) -> str:
    """Schwab sent the chain with every Greek marked "not computed".

    The service flags it (``greeks_census``, ``no_greeks`` on each view): every
    exposure is then zero, so the bars have no length and the walls would be
    ties. One wording on both origins: it names no control, because there is
    nothing the reader can do but wait for Schwab."""
    return (f"Schwab sent no Greeks for {symbol}: every contract's gamma came back "
            "as \"not computed\", so there are no strike bars or walls to draw. "
            "They return when Schwab's data does.")


def show_no_greeks(entry, chart_el, msg, symbol, set_summary) -> bool:
    """Put the no-Greeks sentence in place of the strike bars when the view is
    flagged, and say whether it did. The heatmap is left alone: it still draws
    the session's collected history. Outside ``render`` because that function
    has a size ceiling (tests/test_render_size.py)."""
    if not (entry or {}).get("no_greeks"):
        return False
    chart_el.set_visibility(False)
    msg.text = no_greeks_text(symbol)
    msg.set_visibility(True)
    set_summary("")
    return True


# ── the PUBLIC mode (live.neuralstrike.co/gamma) ───────────────────────────
# One page for every symbol on the dropdown list, instead of one pinned screen
# per symbol. A pick asks options_svc to keep the symbol live
# (``bus_client.request_public_gamma``; the service's hot set), and the page
# reads that symbol's published keys -- the same ``options:gamma_pub:<SYM>``
# family the pinned screens read. Roadmap:
# docs/plans/2026-09-21-public-gamma-any-symbol-roadmap.md, Phase 2.

# No Open Interest (decision D6: its wider chain costs Schwab calls a hot
# symbol must not). Net Prem joined on 2026-12-04, reversing D3: with the app's
# own frame on the website the separate /net-premium screen had no menu entry,
# and the view reads the published net-premium payload, so it costs nothing. Its
# tick-boxes are per tab: the frozen settings store ignores the save. Every view
# the WEBSITE may show; since 2026-12-05 each page shows its own share of them.
PUBLIC_VIEW_ORDER = ["GEX", "Charm", "DEX", "Vanna", "Flow", "Net Prem"]

PUBLIC_SENDING = "Asking for live updates…"
PUBLIC_NOT_ANSWERING = ("Live updates are not answering right now. Showing the "
                        "last data if there is any.")
PUBLIC_SEND_FAILED = ("The request could not be sent. Showing the last data if "
                      "there is any.")
PUBLIC_LIMITED = ("Too many symbol changes from here this hour. Symbols that "
                  "are already live still update.")
# Seconds a request may go unanswered before the page stops saying "asking".
PUBLIC_ANSWER_SEC = 20
# An outcome stamped this long BEFORE the request still answers it (host skew).
_PUBLIC_SKEW_SEC = 5

LIMITER = visitor_limit.Limiter(_pg.picks_per_hour)
log = logging.getLogger(__name__)


def view_order(public=False, family="dealer") -> list[str]:
    """The subtabs a page offers: Dealer Positioning's (``family="dealer"``), Net
    Premium & Flow's (``"flow"``), or every view (``None``); on the website,
    only the ones ``PUBLIC_VIEW_ORDER`` allows. An unknown family is Dealer
    Positioning's."""
    views = _VIEW_ORDER if family is None else FAMILIES.get(family, FAMILIES["dealer"])
    return [v for v in views if not public or v in PUBLIC_VIEW_ORDER]


def _parse_iso(iso):
    try:
        when = _dt.datetime.fromisoformat(str(iso))
    except (TypeError, ValueError):
        return None
    return when if when.tzinfo else when.replace(tzinfo=_dt.timezone.utc)


def public_status_text(symbol, status, sent_at, now, has_snap, *,
                       limited=False, failed=False) -> str:
    """The public page's one line about the symbol on screen. PURE.

    ``status`` is ``cache:options:gamma_public_status`` (or None); ``sent_at``
    when this page last asked for ``symbol`` (or None). An outcome in
    ``status["last"]`` older than the request answers an EARLIER request, so it
    is ignored -- "full" from ten minutes ago says nothing about a slot now."""
    status = status if isinstance(status, dict) else {}
    sym = str(symbol or "").strip().upper()

    def _names(key):
        raw = status.get(key)
        return {str(s).upper() for s in raw} if isinstance(raw, list) else set()

    live = bool(sym) and sym in (_names("permanent") | _names("hot"))
    last = status.get("last")
    rec = last.get(sym) if isinstance(last, dict) and sym else None
    rec = rec if isinstance(rec, dict) else {}
    outcome = rec.get("outcome")
    at = _parse_iso(rec.get("at"))
    if sent_at is None or at is None or \
            (at - sent_at).total_seconds() < -_PUBLIC_SKEW_SEC:
        outcome = None
    if failed and not live:
        return PUBLIC_SEND_FAILED
    if limited and not live:
        return PUBLIC_LIMITED
    if outcome in ("full", "closed"):
        return _pg.OUTCOME_TEXT[outcome]
    if live:
        return _pg.OUTCOME_TEXT["live" if has_snap else "added"]
    if outcome == "added":
        return _pg.OUTCOME_TEXT["added"]
    if sent_at is not None and (now - sent_at).total_seconds() < PUBLIC_ANSWER_SEC:
        return PUBLIC_SENDING
    return PUBLIC_NOT_ANSWERING


def _visitor():
    try:
        from nicegui import context
        return visitor_limit.client_key(context.client.request)
    except Exception:  # noqa: BLE001 - no request is one bucket, not a crash
        return "unknown"


def refloat_rows(rows):
    """History rows with each grid's strike keys back to floats (tuple index 6).

    The rows come off the bus as JSON, whose dict keys are strings, and the pure
    builders sort and compare strikes numerically. Every row handed back is a NEW
    tuple holding a new grid dict: the list read from the bus is shared by every
    open tab and is never written to."""
    out = []
    for r in rows or []:
        r = list(r)
        if len(r) > 6:
            r[6] = _refloat_keys(r[6])
        out.append(tuple(r))
    return out


def view_data(entry):
    """One view's per-strike data as the figure builders take it.

    Every view's result keys its per-strike map under ``"gex"`` (the engine
    uses that name for charm, dex and vanna too). The maps come off the bus as
    JSON, whose dict keys are strings, and the builders sort and compare
    strikes numerically, so the keys are made floats again here. Junk in, the
    empty shape out."""
    raw = (entry or {}).get("data")
    raw = raw if isinstance(raw, dict) else {}
    return {"spot": raw.get("spot"), "strike_count": raw.get("strike_count"),
            "gex": _refloat_keys(raw.get("gex")),
            "hedge_drift_by_strike": _refloat_keys(raw.get("hedge_drift_by_strike"))}


def _heat_setting(key, allowed, default):
    """A stored heatmap choice, or ``default`` when it is not one of ``allowed``
    (an older build's value, or a hand-edited settings file)."""
    value = app_settings.get(key)
    return value if value in allowed else default


def heat_yrange(strikes, spot, spot_path, frame, half):
    """ONE vertical range for the bars and the heatmap, so a strike lines up
    across both panels. The strike frame spans the bars' window around spot,
    widened to the session's spot path (so the price line is never clipped). The
    spot frame is ``half`` strikes either side of price, in the ladder's own
    step.

    Either way the ends sit on the strike ladder (``gamma_heat.raster_range``):
    off it the heatmap's picture draws each strike up to a row away from its
    place on the axis, and the contour lines, which are drawn on the axis, part
    from the colours they trace. The strike frame's ladder is the finest gap,
    the step ``uniform_strike_grid`` fills the heatmap's rows to."""
    if frame == "spot":
        return _heat.spot_frame_range(_strike_step(strikes), half)
    lo, hi = union_range(bar_yrange(strikes, spot), spot_path)
    gaps = [b - a for a, b in zip(strikes, strikes[1:]) if b > a]
    if not gaps:
        return [lo, hi]
    return _heat.raster_range(lo, hi, strikes[0], min(gaps))


class HeatControls:
    """The heatmap's Value, Show, Scale and Frame pickers and its legend strip.

    Module-level so ``render`` holds one object and no per-control handler.
    Built inside the symbol-scoped controls row; ``on_change`` is attached once
    the page's repaint exists. On the public origin the choices live in the
    elements only: settings are frozen there and the store is a no-op.
    Design: docs/plans/2026-10-09-gamma-heatmap-value-scale-frame-design.md"""

    def __init__(self):
        from nicegui import ui
        self.value = ui.select(
            dict(_heat.VALUES),
            value=_heat_setting("gamma_heat_value", _heat.VALUES, "net"),
            label="Value").props("dense options-dense").classes("w-24")
        self.value.tooltip(
            "What each cell holds. Size is calls plus puts, coloured by which "
            "way the strike leans: a strike whose calls and puts cancel is "
            "empty in Net and bright in Size.")
        self.show = ui.select(
            _heat.show_labels(_heat_cfg.change_window_min()),
            value=_heat_setting("gamma_heat_show", _heat.SHOWS, "level"),
            label="Show").props("dense options-dense").classes("w-44")
        self.show.tooltip(_heat.SHOW_HELP)
        self.scale = ui.select(
            dict(_heat.SCALES),
            value=_heat_setting("gamma_heat_scale", _heat.SCALES, "locked"),
            label="Scale").props("dense options-dense").classes("w-36")
        self.scale.tooltip(
            "Locked keeps one colour meaning one amount all session; it is set "
            "from the session's first hour. Adaptive stretches the colours over "
            "whatever is on screen. Share of column shows each time's shape.")
        self.frame = ui.select(
            dict(_heat.FRAMES),
            value=_heat_setting("gamma_heat_frame", _heat.FRAMES, "strike"),
            label="Frame").props("dense options-dense").classes("w-28")
        self.frame.tooltip(
            "What the vertical axis measures. From spot puts price on a flat "
            "line through the middle, so the flip and the walls move: a wall "
            "sliding toward the centre is one price is approaching.")
        self.smooth = ui.select(
            dict(_heat.SMOOTHS),
            value=_heat_setting("gamma_heat_smooth", _heat.SMOOTHS, "medium"),
            label="Smooth").props("dense options-dense").classes("w-28")
        self.smooth.tooltip(_heat.SMOOTH_HELP)
        self.contours = ui.switch(
            "Contours", value=bool(app_settings.get("gamma_heat_contours")))
        self.contours.props("dense").classes("text-xs")
        self.contours.tooltip(
            "Draw lines of equal value over the heat map, at the top of the "
            "colour scale, half of it and a quarter. Lines packed close "
            "together mark where the positioning changes fast across strikes.")
        # ml-auto: the strip sits at the right end of the controls row.
        self.legend = ui.html("").classes("ml-auto")
        self._sided, self._lock, self._lock_time = True, None, ""

    def on_change(self, repaint, resync):
        """``repaint`` redraws from the snapshot held. A frame change also runs
        ``resync`` first: it decides which of the spot overlay's pickers show."""
        self.value.on_value_change(
            overlay_handler("gamma_heat_value", str, repaint))
        self.show.on_value_change(
            overlay_handler("gamma_heat_show", str, repaint))
        self.scale.on_value_change(
            overlay_handler("gamma_heat_scale", str, repaint))
        self.frame.on_value_change(overlay_handler(
            "gamma_heat_frame", str, lambda: (resync(), repaint())))
        self.contours.on_value_change(
            overlay_handler("gamma_heat_contours", bool, repaint))
        self.smooth.on_value_change(
            overlay_handler("gamma_heat_smooth", str, repaint))

    def sync(self, view, overlays=()):
        """Shown on the four Greek views only: the other views have no cells.

        ``overlays`` are the page's Spot and Bar pickers. Measured from spot,
        price is always the flat line, so they would be dead knobs and are hidden
        there. The Level movement switch is NOT one of them: it works in both
        frames. Call it AFTER the page has set their visibility by its own rules."""
        on = view in _VIEWS
        for el in (self.value, self.show, self.scale, self.frame, self.contours,
                   self.smooth, self.legend):
            el.set_visibility(on)
        if on and self.frame.value == "spot":
            for el in overlays:
                el.set_visibility(False)

    def read(self, grid, rows, strikes, entry):
        """This paint's keywords for BOTH figure builders: the value to draw, the
        strikes to mark as balanced, the scale and the view's scale lock, and the
        vertical frame with the spot frame's height.

        A session stored before cells carried a call and a put can draw net
        only. The picker is then disabled and the paint falls back to net, but
        the reader's choice is left in the picker (writing to it would fire the
        change handler from inside a paint) and returns with the next sided
        session."""
        self._sided = _heat.has_sides([grid] + [r[6] for r in rows if len(r) > 6])
        self.value.set_enabled(self._sided)
        self.legend.content = ""        # refilled by show_legend when a heatmap is drawn
        lock = (entry or {}).get("scale_lock")
        self._lock = lock if isinstance(lock, dict) else None
        # When the lock was (or will be) set: the session's first row plus its
        # minutes. The service's own figure when it has published one.
        minutes = (self._lock or {}).get("minutes") or _heat_cfg.lock()["minutes"]
        first = rows[0][0] if rows else None
        due = first + 60 * minutes if _is_level(first) else None
        # No lock although its time has passed (a snapshot that predates the
        # field, rows the service could not read): there is nothing to wait
        # for, so no time is shown and the caption says the scale adapts.
        overdue = (due is not None and not self._lock
                   and _is_level(rows[-1][0]) and rows[-1][0] >= due)
        self._lock_time = _fmt_ts(due) if due is not None and not overdue else ""
        scale = self.scale.value if self.scale.value in _heat.SCALES else "adaptive"
        out = {"mode": "net", "balanced": [], "scale": scale, "lock": self._lock,
               "frame": self.frame.value if self.frame.value in _heat.FRAMES
               else "strike",
               # The spot frame's height: the strikes the service keeps around
               # the session's low and high for it, so it is never short of
               # data. With that crop turned off (0) it is the display window
               # tall and shows gaps where a column has no strikes.
               "half": _heat_cfg.spot_side() or _heat_cfg.n_side(),
               "show": self.show.value if self.show.value in _heat.SHOWS
               else "level",
               "change_window_min": _heat_cfg.change_window_min(),
               # The contour settings while the switch is on, else None.
               "contours": _heat_cfg.contours() if self.contours.value else None,
               # The smoothing widths for the strength chosen, or None for Off.
               "smooth": _heat.smooth_args(self.smooth.value, _heat_cfg.smooth())}
        if self._sided and self.value.value in _heat.VALUES:
            out["mode"] = self.value.value
            out["balanced"] = _heat.balanced_marks(grid, strikes,
                                                   **_heat_cfg.balanced())
        return out

    def basis(self, rows):
        """The grid the bars subtract in a change view (None for the level): the
        row the heatmap's last column is measured from, so the two panels agree."""
        show = self.show.value if self.show.value in _heat.SHOWS else "level"
        return _heat.basis_grid(rows, show, _heat_cfg.change_window_min())

    def show_legend(self, view, legend):
        scale, mode = legend.get("scale"), legend.get("mode") or "net"
        self.legend.content = _heat.legend_svg(
            legend.get("zmax"),
            _heat.scale_caption(scale, self._lock, mode, self._lock_time),
            HEAT_STOPS,
            unit="%" if scale == "share" else _heat.UNITS.get(view, ""))


def overlay_handler(key, cast, after):
    """A change handler for one persisted overlay choice: store it, then repaint.

    Module-level so ``render`` holds no per-control handler. ``after`` is the
    page's repaint, run from the snapshot the page already holds (no refetch).
    The store is a no-op on the public origin, where settings are frozen and the
    choice lives in the element."""
    @guard
    def _on_change(e):
        app_settings.set(key, cast(e.value))
        after()
    return _on_change


# The panels under the charts are stacked, so a strike has to sit at the same
# place across each of them: one left and one right margin (Highcharts sizes
# them to each chart's own labels otherwise), and an axis that is the strike
# window exactly, never rounded out to a tick.
UNDER_MARGIN_LEFT = 56       # room for the ridge plot's time labels
UNDER_MARGIN_RIGHT = 16


def _strike_axis(fig, lo=None, hi=None):
    """Give a panel under the charts the shared strike axis: ``lo`` … ``hi``
    across the same plot box as the others. With no window the keys are still
    written (as None), so an in-place update clears an old one."""
    fig["chart"]["marginLeft"] = UNDER_MARGIN_LEFT
    fig["chart"]["marginRight"] = UNDER_MARGIN_RIGHT
    fig["xAxis"].update({"min": lo, "max": hi, "startOnTick": False,
                         "endOnTick": False, "minPadding": 0, "maxPadding": 0})
    return fig


def _reflow_later(plot):
    """Resize a chart to its box one tick from now. A chart that mounted hidden
    measured a zero-width box, and ``chart.update()`` does not resize it."""
    from nicegui import ui
    plot_id = plot.id
    ui.timer(0.05, guard(lambda: ui.run_javascript(
        f"getElement({plot_id})?.chart?.reflow()")), once=True)


# ── the gravity well ─────────────────────────────────────────────────────────
def well_points(data, spot):
    """The well's ground: the bars' own net values, in the bars' own window
    around spot, as ``gamma_well.terrain`` points. So the two panels can never
    disagree about what a strike holds. The height scale is
    ``config/gamma_heat.toml [well] height``."""
    b = bars_from_gex(data, spot)
    return _well.terrain(b["strikes"], b["nets"], scale=_heat_cfg.well_height())


def well_figure(points, spot, flip=None, height=WELL_HEIGHT):
    """The gravity well as Highcharts options: net gamma by strike drawn as
    ground (``gamma_well``), price as a ball on it, and the low point the ground
    slopes to.

    Three series ALWAYS (ground, price, low point), empty when there is nothing
    to draw, because the panel updates in place. The ground is ONE area series
    split by a zone at zero: below the line is positive gamma, above it
    negative. It is shaded between the ground and the zero line ONLY, so a
    colour always means that sign of gamma (shaded to the bottom of the plot,
    the valley colour ran under every hill). A plain ``area``, not a spline:
    the ball's height is on the straight line between two strikes, and a curve
    would leave it floating off the ground."""
    # No ball on ground with no shape (every net zero): see gamma_well.empty.
    result = _well.read(points, spot) if not _well.empty(points) else None
    no_fade = {"inactive": {"enabled": False}, "hover": {"enabled": False}}
    ball, low = [], []
    if result:
        ball = [{"x": spot, "y": result["height"], "tag": _well.arrow(result)}]
        if result["direction"]:
            low = [[result["floor"], result["floor_height"]]]
    strikes = [p[_well.STRIKE] for p in points]
    on_ground = (_is_level(flip) and strikes and strikes[0] <= flip <= strikes[-1])
    fig = _base_chart("area", height)
    fig["chart"]["backgroundColor"] = "transparent"
    fig.update({
        # Says so when the height is not in proportion to the dollars.
        "title": {"text": "GAMMA as ground · valleys damp moves, hills amplify them"
                          + (" · square-root height"
                             if _heat_cfg.well_height() == "root" else ""),
                  "style": {"color": FONT, "fontSize": "13px"}},
        "xAxis": {**_dark_axis(), "title": {"text": None},
                  "labels": {"style": {"color": FONT}, "format": "{value:,.0f}"},
                  "plotLines": ([_strike_plotline(flip, FLIP_COLOR, "Dash",
                                                  f"Gamma flip {_fmt.price(flip)}")]
                                if on_ground else [])},
        # Height is minus net gamma: the axis carries no numbers, only the line
        # where net gamma is zero. The dollars are in each strike's tooltip.
        "yAxis": {**_dark_axis(), "title": {"text": None}, "gridLineWidth": 0,
                  "labels": {"enabled": False},
                  # Headroom, so the ball's label clears the ball at a peak.
                  "maxPadding": 0.3, "minPadding": 0.12,
                  "plotLines": [{"value": 0, "color": "#6b7890", "width": 1,
                                 "dashStyle": "Dash", "zIndex": 3,
                                 "label": {"text": "zero gamma", "align": "left",
                                           "x": 4, "y": -4,
                                           "style": {"color": "#8a97ad",
                                                     "fontSize": "10px"}}}]},
        "series": [
            {"type": "area", "name": "Ground", "threshold": 0, "lineWidth": 1.5,
             "data": [{"x": k, "y": h, "g": n} for k, h, n in points],
             "marker": {"enabled": False}, "states": no_fade,
             "zoneAxis": "y",
             "zones": [{"value": 0, "color": POS_COLOR, "fillColor": WELL_VALLEY_FILL},
                       {"color": NEG_COLOR, "fillColor": WELL_HILL_FILL}],
             "tooltip": {"headerFormat": "",
                         "pointFormat": "Strike {point.x:,.2f} · net gamma "
                                        "{point.g:,.0f}"}},
            {"type": "scatter", "name": "Price", "data": ball, "color": PRICE_LINE,
             "marker": {"symbol": "circle", "radius": 7, "fillColor": PRICE_LINE,
                        "lineColor": "#0b1020", "lineWidth": 2},
             "states": no_fade, "zIndex": 6,
             "dataLabels": {"enabled": True, "format": "{point.tag}", "y": -14,
                            "crop": False, "overflow": "allow",
                            "style": {"color": FONT, "fontSize": "11px",
                                      "textOutline": "none"}},
             "tooltip": {"headerFormat": "", "pointFormat": "Price {point.x:,.2f}"}},
            {"type": "scatter", "name": "Low point", "data": low,
             "color": BALANCED_COLOR, "enableMouseTracking": False,
             "marker": {"symbol": "diamond", "radius": 5}, "states": no_fade,
             "zIndex": 5},
        ],
    })
    # The bars' window, as the ridge plot's axis is: the two line up.
    return _strike_axis(fig, *((strikes[0], strikes[-1]) if strikes else ()))


class WellPanel:
    """The gravity well: a switch in the controls row and a panel under the
    charts. Gamma view only, and off until the switch is turned on.

    Module-level, like ``HeatControls``, so ``render`` holds one object: it is
    built where the switch goes, ``mount`` is called where the panel goes, and
    ``paint`` is the first thing every repaint does, so each of that function's
    early returns leaves the panel hidden.
    Design: docs/plans/2026-10-10-gamma-contours-and-well-design.md"""

    def __init__(self, repaint):
        from nicegui import ui
        self.switch = ui.switch("Gravity well",
                                value=bool(app_settings.get("gamma_well")))
        self.switch.props("dense").classes("text-xs")
        self.switch.tooltip(
            "Draw the gamma profile as ground under the charts. Valleys are "
            "positive gamma, where dealer hedging damps moves; hills are "
            "negative gamma, where it amplifies them. The ball is the price. "
            "A picture of the profile as it stands, not a forecast.")
        self.switch.on_value_change(overlay_handler("gamma_well", bool, repaint))
        self.plot = self.note = None

    def mount(self):
        """Create the panel here, hidden. A chart that mounts hidden measures a
        zero-width box, so ``paint`` reflows it each time it is shown."""
        from nicegui import ui
        self.plot = ui.highchart(well_figure([], None)).classes("w-full")
        self.note = ui.label("").classes(f"w-full text-xs {MUTED}")
        self.plot.set_visibility(False)
        self.note.set_visibility(False)

    def _reflow(self):
        _reflow_later(self.plot)

    def paint(self, view, snap):
        """Draw the well from the snapshot held, or hide it. The switch itself
        is offered on the Gamma view only: valleys and hills are a statement
        about gamma, and another view's numbers as ground would mean nothing."""
        on_view = view == "GEX"
        self.switch.set_visibility(on_view)
        entry = ((snap or {}).get("views") or {}).get("GEX") or {}
        data = view_data(entry)
        spot = data.get("spot") or (snap or {}).get("spot")
        points = (well_points(data, spot)
                  if on_view and self.switch.value and _is_level(spot) else [])
        shown = len(points) >= 2
        self.plot.set_visibility(shown)
        self.note.set_visibility(shown)
        if not shown:
            return
        _set_figure(self.plot, well_figure(points, spot, flip=entry.get("flip")))
        self.note.set_text(_well.caption(_well.read(points, spot), spot,
                                         empty=_well.empty(points)))
        self._reflow()


# ── the ridge plot ───────────────────────────────────────────────────────────
def ridge_model(rows, mode, lo, hi):
    """``(ridges, mode drawn)`` for one view's history rows: the readings
    ``gamma_ridge.pick`` chooses, as ``gamma_ridge.ridges``, over the strikes in
    ``[lo, hi]``, in the value the heatmap is drawing.

    A session stored before cells carried a call and a put has nothing in
    Calls, Puts or Size; it is drawn in net, and the mode handed back says so,
    so the title cannot name a value that is not on screen."""
    cfg = _heat_cfg.ridge()
    mode = mode if mode in _heat.VALUES else "net"
    m = heatmap_matrix(rows, mode)
    if not m["y"] and mode != "net":
        mode, m = "net", heatmap_matrix(rows, "net")
    times = [r[0] for r in rows]
    columns = _ridge.pick(times, cfg["every_min"],
                          most=_ridge.slots(cfg["every_min"]))
    return (_ridge.ridges(m["y"], m["z"], times, m["spots"], columns, lo=lo, hi=hi,
                          scale=cfg["height"], overlap=cfg["overlap"]), mode)


def ridge_figure(ridges, view="GEX", mode="net", height=RIDGE_HEIGHT, window=None):
    """The ridge plot as Highcharts options: one ``arearange`` series a ridge,
    the earliest first so the latest is drawn in front, and one scatter series
    of price dots.

    The chart ALWAYS holds ``gamma_ridge.slots`` ridge series, empty until their
    time comes, because it updates in place and its series count must not
    change. A ridge is coloured along the strike axis by the sign of its value
    (zones on x); its height is the value's size, so a negative strike is a
    hill too. The time of each ridge is a label on its baseline.

    ``window`` is ``(lowest, highest)`` strike of the bars' window. The axis is
    that exactly, whether or not a ridge reaches its edges, so the panel lines
    up with the gravity well above it (``_strike_axis``)."""
    cfg = _heat_cfg.ridge()
    count = _ridge.slots(cfg["every_min"])
    ridges = list(ridges)[:count]
    no_fade = {"inactive": {"enabled": False}, "hover": {"enabled": False}}
    tints = {1: (POS_COLOR, RIDGE_ABOVE_FILL), -1: (NEG_COLOR, RIDGE_BELOW_FILL)}
    series = []
    for i in range(count):
        r = ridges[i] if i < len(ridges) else None
        zones = []
        for upto, sign in (r["zones"] if r else ()):
            color, fill = tints[sign]
            zones.append({"color": color, "fillColor": fill,
                          **({} if upto is None else {"value": upto})})
        series.append({
            "type": "arearange", "name": _fmt_ts(r["ts"]) if r else "",
            # Heights to four places: a row is ~30 px, and the digits past that
            # were a third of what each repaint sent.
            "data": [{"x": k, "low": round(low, 4), "high": round(high, 4), "v": v}
                     for k, low, high, v in (r["points"] if r else ())],
            "lineWidth": 1, "marker": {"enabled": False}, "states": no_fade,
            "zoneAxis": "x", "zones": zones,
            "tooltip": {"headerFormat": "",
                        "pointFormat": "{series.name} · strike {point.x:,.2f} · "
                                       "{point.v:,.0f}"}})
    series.append({
        "type": "scatter", "name": "Price", "color": PRICE_LINE,
        "data": [[r["spot"], r["baseline"]] for r in ridges if r["spot"] is not None],
        "marker": {"symbol": "circle", "radius": 3, "fillColor": PRICE_LINE,
                   "lineColor": "#0b1020", "lineWidth": 1},
        "enableMouseTracking": False, "states": no_fade, "zIndex": 40})
    rows = max(len(ridges) - 1, 0)
    top = max((high for r in ridges for _k, _low, high, _v in r["points"]),
              default=rows + cfg["overlap"])
    top = min(top, rows + RIDGE_HEADROOM * cfg["overlap"])
    value = "" if mode == "net" else " " + _heat.VALUES.get(mode, "").lower()
    fig = _base_chart("arearange", height)
    fig["chart"]["backgroundColor"] = "transparent"
    fig.update({
        "title": {"text": f"{_view_label(view)}{value} by strike through the session"
                          f" · a profile every {cfg['every_min']} min"
                          " · white dot = price"
                          + (" · square-root height" if cfg["height"] == "root" else ""),
                  "style": {"color": FONT, "fontSize": "13px"}},
        "xAxis": {**_dark_axis(), "title": {"text": None},
                  "labels": {"style": {"color": FONT}, "format": "{value:,.0f}"}},
        # One row a ridge, the earliest on top. The axis carries no numbers:
        # each baseline is labelled with its time, in the left margin.
        "yAxis": {**_dark_axis(), "title": {"text": None}, "gridLineWidth": 0,
                  "labels": {"enabled": False}, "startOnTick": False,
                  "endOnTick": False, "min": -0.4,
                  "max": top + 0.4,
                  "plotLines": [{"value": r["baseline"], "color": "#26324a",
                                 "width": 1, "zIndex": 1,
                                 "label": {"text": _fmt_ts(r["ts"]), "align": "left",
                                           "x": 10 - UNDER_MARGIN_LEFT, "y": 4,
                                           "style": {"color": FONT,
                                                     "fontSize": "10px"}}}
                                for r in ridges]},
        "series": series,
    })
    return _strike_axis(fig, *(window or ()))


class RidgePanel:
    """The ridge plot: a switch in the controls row and a panel under the
    charts, on the four Greek views. Off until the switch is turned on.
    Design: docs/plans/2026-10-10-gamma-ridge-plot-design.md"""

    def __init__(self, repaint):
        from nicegui import ui
        self.switch = ui.switch("Ridge plot",
                                value=bool(app_settings.get("gamma_ridge")))
        self.switch.props("dense").classes("text-xs")
        self.switch.tooltip(
            f"Draw the by-strike profile every {_heat_cfg.ridge()['every_min']} "
            "minutes through the session, stacked front to back with the "
            "earliest on top and now in front. A ridge growing down the stack "
            "is the positioning building at that strike. It follows the Value "
            "picker.")
        self.switch.on_value_change(overlay_handler("gamma_ridge", bool, repaint))
        self.plot = None

    def mount(self):
        """Create the panel here, hidden; ``paint`` reflows it when shown."""
        from nicegui import ui
        self.plot = ui.highchart(ridge_figure([])).classes("w-full")
        self.plot.set_visibility(False)

    def _reflow(self):
        _reflow_later(self.plot)

    def paint(self, view, snap, hist, mode):
        """Draw the ridges from the view's history rows, or hide the panel. The
        strikes are the bars' own window, so the two never show different ones."""
        on_view = view in _VIEWS
        self.switch.set_visibility(on_view)
        ridges, span = [], None
        if on_view and self.switch.value and snap:
            data = view_data((snap.get("views") or {}).get(view))
            spot = data.get("spot") or snap.get("spot")
            window = bars_from_gex(data, spot)["strikes"]
            if window:              # no price, no window: the bars are empty too
                span = (window[0], window[-1])
                ridges, mode = ridge_model(refloat_rows((hist or {}).get(view)),
                                           mode, *span)
        shown = any(r["points"] for r in ridges)
        self.plot.set_visibility(shown)
        if not shown:
            return
        _set_figure(self.plot, ridge_figure(ridges, view, mode, window=span))
        self._reflow()


class UnderCharts:
    """The opt-in panels under the two charts: the gravity well and the ridge
    plot. One object, so ``render`` holds three lines for both: it is built
    where their switches go, ``mount`` is called where the panels go, and
    ``paint`` is the first thing every repaint does, so each of that function's
    early returns leaves them hidden."""

    def __init__(self, repaint):
        self.well, self.ridge = WellPanel(repaint), RidgePanel(repaint)

    def mount(self):
        self.well.mount()
        self.ridge.mount()

    def paint(self, view, snap, hist, mode):
        self.well.paint(view, snap)
        self.ridge.paint(view, snap, hist, mode)


def render(symbol: str | None = None, view: str | None = None,
           public: bool = False, tab: str | None = None, family: str = "dealer"):
    """The Dealer Positioning page, or with ``family="flow"`` Net Premium & Flow.

    ``symbol`` and ``view`` are PINS used by the public live screens (Gamma is
    $SPX/GEX, Net Prem is symbol-independent, Premium Divergence is Flow on SPY
    and on QQQ). Both default to ``None``, which is today's behaviour exactly:
    the view opens on GEX and the symbol comes from the handoff stash or the
    cached snapshot. Pinning the REAL render rather than writing a second
    read-only one means there is one implementation, so the published screen
    cannot drift from the private page.

    ``public=True`` is the public Gamma page: the dropdown and the subtabs, over
    the published keys of whichever symbol a visitor picks, and no command. See
    ``PUBLIC_VIEW_ORDER`` and :func:`public_status_text`. ``tab``: :func:`first_view`."""
    import bus_client
    from nicegui import ui, run

    # The Flow/Net Prem console panels' ONE escape-hatch: a keyframes animation
    # cannot be an inline style, and those panels are raw ui.html fragments.
    # ``[flow]`` survives the kit migration entirely — .fx-pulse is the live dot
    # and .fx-panel's crosshair cursor IS the readout affordance.
    ui.add_css(FLOW_KEYFRAMES_CSS)
    clock = _timing.for_page(lambda: (_current_symbol(), view_toggle.value))

    # state["snap"] is the cached snapshot from the bus (None until first read).
    # ``fetching`` is an in-flight guard so a slow off-loop big-payload read
    # (cache:options:gamma, ~0.4 MB since the 2026-08-20 history split, plus the
    # visible view's ~1.1 MB history key) can't pile up across 2 s poll ticks.
    # state["netprem"] is the (separate, ~500 KB) cache:options:net_premium payload
    # with its own in-flight guard — it is symbol-independent, so it is NOT part of
    # the gamma snapshot and must not share the big snapshot's ``fetching`` latch.
    # state["hist"] caches per-view history rows {view: rows}, each fetched from its
    # OWN key on demand and CLEARED whenever the gamma version moves. The page draws
    # one view at a time, so only the views actually looked at are ever paid for.
    state: dict = {"snap": None, "countdown": 120, "fetching": False,
                   "netprem": None, "np_fetching": False, "np_bulk": False,
                   "hist": {}, "fwd": {}, "hist_fetching": False}
    # Last-seen bus cache versions for the fetch-free repaint/dialog timers.
    seen = {"gamma": None, "explain": None, "analyze": None, "status": None,
            "netprem": None}

    # View picker as SUBTABS directly under the main tab strip (2026-07-11 — was a
    # ui.toggle button group in the header row): a second tab level, styled by the
    # shared .compact-subtabs rule. Renders into shell.subtab_slot() (the slot the
    # shell mounts beneath the strip); falls back inline if the slot is absent.
    # Same value/on_value_change API as the old toggle, so the wiring is unchanged.
    import shell as _shell

    _pinned_view = first_view(view, tab, public, family)   # ?tab= opens a subtab
    # WHERE this page reads from. Bare = the private page's shared slot, exactly
    # as before; pinned = that symbol's own published key, because the shared slot
    # holds whatever the app last looked at (see snapshot_view). One renderer, two
    # data sources — so the drift risk sits in the data, not in the drawing.
    _snap_view = snapshot_view(symbol)
    # ...and the key the header's Updated stamp reads, which is the same one
    # except on the render that draws no snapshot at all — see stamp_view.
    _stamp_view = stamp_view(symbol, view)
    # Whether this render may command the service at all. Resolved once, here, so
    # every enqueue site and every control that reaches one reads the same
    # answer — see may_enqueue.
    _may_enqueue = may_enqueue(symbol, view, public)
    # The public Gamma page: a real dropdown and real subtabs, over the
    # PUBLISHED key of whichever symbol is on screen (see _sv), and no command.
    _public = bool(public)
    # The visitor's hot-set bookkeeping: when this page last asked for the
    # symbol on screen, the service's status view, and whether the ask was
    # refused before it left (the per-visitor limit) or failed to send.
    pub = {"sent_at": None, "status": None, "limited": False, "failed": False}
    _visitor_key = _visitor() if _public else None
    # Whether this render reads a gamma snapshot at all — see reads_snapshot.
    # Both flags are resolved HERE so every read site and every control asks the
    # same question once.
    _reads_snap = reads_snapshot(view)

    def _build_view_tabs():
        tabs = tour_mark(ui.tabs(value=_pinned_view).classes("compact-subtabs"), family,
                         "gamma-views", "net-premium-flow-views").props("dense no-caps inline-label align=left")
        with tabs:
            for v in view_order(_public, family):
                tab = ui.tab(v, label=_view_label(v))
                _h = _page_help.subtab_help(FAMILY_ROUTE[family], v)
                if _h:
                    with tab:
                        ui.tooltip(_h).props("delay=350 max-width=340px")
        return tabs

    if shows_view_picker(view):
        _slot = _shell.subtab_slot()
        if _slot is not None:
            with _slot:
                view_toggle = _build_view_tabs()
        else:
            view_toggle = _build_view_tabs()
        # "… › Dealer Positioning › Gamma". Needs a labeller: the tab VALUES are
        # the engine keys (GEX/DEX), while the strip shows GAMMA/DELTA — the
        # header should read what the tab reads, in sentence case rather than the
        # strip's caps.
        _shell.bind_breadcrumb_leaf(
            view_toggle, lambda v: _view_label(_shell._view_name(v)).title())
    else:
        # A pinned (public) screen shows exactly its one view, so there is no
        # picker to build — and no tabs element for the breadcrumb to bind to
        # (the live shell has no breadcrumb either). Everything downstream reads
        # ``view_toggle.value``, which is the pinned view and never moves.
        view_toggle = _PinnedView(_pinned_view)

    sched_btns = {}
    _sched_titles = {}

    # The kit page column. Held in a name and re-entered (``with page_col:``)
    # rather than wrapped around the whole of ``render`` in one block: the
    # widget-building regions below are interleaved with the closures that
    # repaint them, and those closures belong at render's own indent — a dozen
    # tests slice them out of the source by name.
    page_col = kit.page()
    with page_col:
        # ⚠ ``stale=False`` is a decision, not a default. The stamp reads the key
        # this render DRAWS from (see stamp_view), and ``refresh_gamma_current``
        # genuinely stops after the close — so ``alerts.stale_after`` would paint
        # it amber 45 minutes after 15:20 CT every evening and all weekend: a true
        # reading of the key's age and a false one about the page. Turning it on
        # would mean adding the view to ``alerts.RTH_ONLY_VIEWS``, which moves the
        # nav badge — a bigger decision than this migration.
        # The public page's stamp follows the symbol on screen, so it is driven
        # by _public_stamp below; a fixed view here would stamp $SPX's key (or,
        # with no symbol at all, the private page's shared slot).
        head = kit.header(FAMILY_TITLE[family], view=None if _public else _stamp_view, stale=False)
        tour_mark(head.row, family, "gamma-header", "net-premium-flow-header")
        with head.actions:
            # Explain and Analyze both ENQUEUE, and both cost the owner money —
            # gamma_explain builds a standalone infographic, gamma_analyze is a
            # PAID Claude call, once per click with no rate limit in front of it.
            # A pinned (public) render builds neither; see may_enqueue. ABSENT,
            # never merely disabled: a caption on a public screen is a control
            # that reads as available.
            #
            # Each holds its own button while it works (kit.set_busy in the
            # request, released in the matching _watch_*) — the design's rule for
            # a button that starts work, and on Analyze the only thing standing
            # between an impatient second click and a second paid call. The
            # "opens in a new tab" forecast lives in the tooltip, where it is
            # durable, rather than in a toast that says what a spinner says.
            explain_btn = (kit.button(
                "Explain", icon="help",
                tooltip="Build the plain-English infographic for this symbol. It "
                        "opens in a new tab when it is ready.")
                if _may_enqueue else None)
            analyze_btn = (kit.button(
                "Analyze", icon="psychology",
                tooltip="Ask Claude to read $SPX / SPY / QQQ dealer positioning. "
                        "A paid call, once per click; the answer opens in a new "
                        "tab after a few seconds.")
                if _may_enqueue else None)
            # Briefings SENDS no command, so may_enqueue's rule did not reach it —
            # but it is still a live control on a public screen, and a worse one
            # than a dead button: its items navigate to /options/analyze, a route
            # the live process does not serve, and what they open is the OWNER'S
            # PAID Claude briefing. A pinned render does not build it.
            #
            # Leaving ``sched_btns`` empty is load-bearing, not incidental:
            # ``_SCHED_VIEWS`` is derived from it, so the 2 s poll stops probing
            # the four briefing versions and ``_sync_sched_btns`` loops over
            # nothing.
            briefings_btn = (kit.button("Briefings", icon="schedule")
                             if _may_enqueue else None)
            if briefings_btn is not None:
                with briefings_btn:
                    _briefings_menu = ui.menu()
                    with _briefings_menu:
                        for _slot, _title in _SCHED_SLOTS:
                            _mi = ui.menu_item(
                                _title,
                                on_click=lambda s=_slot: _shell.navigate_to(
                                    f"/options/analyze?slot={s}", new_tab=True))
                            _mi.classes(f"text-[#cdd8ee] {_SCHED_DIM}")
                            _mi.set_enabled(False)
                            _mi.tooltip(f"{_title} $SPX/SPY/QQQ briefing — "
                                        "not generated yet today")
                            sched_btns[_slot] = _mi
                            _sched_titles[_slot] = _title
            # PRIMARY, and built LAST so it sits rightmost — the kit's header
            # rule. It ENQUEUES a chain fetch, so a pinned render does not build
            # it either. ⚠ "Refresh now" retires here: the design names the
            # two-word form as one of the spellings the one word replaces.
            fetch_btn = (kit.button("Refresh", kind="primary", icon="refresh")
                         if _may_enqueue else None)

        # The symbol-scoped controls. A plain row rather than kit.control_bar():
        # every one of them is hidden together on Net Prem (_sync_spot_controls),
        # and a bordered card with nothing in it is worse than no card. The
        # floating Quasar labels stay — they are what the may_enqueue proof reads
        # a control's caption off.
        with tour_mark(ui.row().classes("items-center gap-3 flex-wrap w-full"), family, "gamma-controls"):
            if _may_enqueue:
                _sym_opts = symbol_options(bus_client.read("options:gamma_symbols"))
                symbol_in = select_all_on_focus(
                    ui.select(kit.symbol_choices(_sym_opts), value=_DEFAULT_SYMBOL,
                              with_input=True, label="Symbol").classes("w-40"))
            elif _public:
                # The dropdown's list is the one options_svc publishes FOR this
                # page (never the private key); typing filters it, and nothing
                # outside it can be chosen. The service re-checks every pick.
                _sym_opts = symbol_options(bus_client.read(_pg.SYMBOLS_VIEW))
                symbol_in = select_all_on_focus(
                    ui.select(kit.symbol_choices(_sym_opts), value=_DEFAULT_SYMBOL,
                              with_input=True, label="Symbol").classes("w-40"))
            else:
                symbol_in = _PinnedSymbol(_DEFAULT_SYMBOL)
            # Overlay the intraday movement of the flip + walls on the heatmap. Off by
            # default (it adds three lines to an already-dense chart); the choice is
            # persisted so it survives navigation and restarts.
            tracks_sw = ui.switch("Level movement",
                                  value=bool(app_settings.get("gamma_level_tracks")))
            tracks_sw.props("dense").classes("text-xs")
            tracks_sw.tooltip("Show where the gamma flip and the call/put walls sat "
                              "through the session, not just now")
            # Spot overlay style. Candles/OHLC are BUCKETED from the same 1-min spot
            # samples the line draws (see ohlc_bars); the bar-size picker is hidden for
            # the line, where it would mean nothing.
            spot_style_sel = ui.select(
                {"line": "Line", "candle": "Candles", "ohlc": "OHLC"},
                value=app_settings.get("gamma_spot_style") or "line",
                label="Spot").props("dense options-dense").classes("w-28")
            spot_style_sel.tooltip("How to draw the spot price over the heatmap")
            spot_int_sel = ui.select(
                {1: "1 min", 5: "5 min", 15: "15 min"},
                value=app_settings.get("gamma_spot_interval") or 5,
                label="Bar").props("dense options-dense").classes("w-24")
            spot_int_sel.tooltip("Bar size for candles / OHLC. Highs and lows are "
                                 "sampled once a minute, so wicks understate the true "
                                 "intra-minute range.")
            under = UnderCharts(lambda: _render_view())  # two switches; mounted below
            heat = HeatControls()       # what a cell holds, and the legend strip
            # The public page's line about the symbol on screen: live, loading,
            # every slot taken, or outside market hours (public_status_text).
            pub_line = (ui.label("").classes(f"text-xs {MUTED}")
                        if _public else None)
            fut_note = ui.label("").classes(f"text-xs {MUTED}")   # a future's band

    # --- Net Prem controls (this view only) ---------------------------------
    # Shown/hidden as one block by _sync_np_controls, the same way the Bar-size
    # picker hides for the line spot style: a control that does nothing on the
    # active view is worse than no control.
    #
    # The persisted selection only SEEDS the checkboxes. Everything downstream
    # derives the plotted list from the checkbox map (_np_current), so a
    # hand-edited settings.json naming a retired ticker simply matches no
    # checkbox and self-heals — there is no `list.index()` to raise, which
    # @guard would re-raise into a 500.
    _np_seed = app_settings.get("gamma_netprem_symbols")
    _np_seed = {s for s in (_np_seed if isinstance(_np_seed, (list, tuple)) else [])
                if isinstance(s, str)}
    _np_group_labels = {g["key"]: g["label"] for g in NET_PREM_GROUPS}
    _np_group0 = app_settings.get("gamma_netprem_group")
    if _np_group0 not in _np_group_labels:
        _np_group0 = NET_PREM_GROUPS[0]["key"]
    _np_mode0 = app_settings.get("gamma_netprem_mode")
    if _np_mode0 not in NET_PREM_MODES:
        _np_mode0 = "dollars"

    with page_col:
        np_boxes: dict = {}          # symbol -> ui.checkbox (built once, all groups)
        with tour_mark(ui.column().classes("w-full gap-1"), family, None, "net-premium-flow-symbols") as np_box:
            with ui.row().classes("items-center gap-3 flex-wrap w-full"):
                np_group_tabs = ui.tabs(value=_np_group0).classes("compact-subtabs").props(
                    "dense no-caps inline-label align=left")
                with np_group_tabs:
                    for _g in NET_PREM_GROUPS:
                        _gtab = ui.tab(_g["key"], label=_g["label"])
                        _gh = _page_help.subtab_help(FAMILY_ROUTE[family], _g["key"])
                        if _gh:
                            with _gtab:
                                ui.tooltip(_gh).props("delay=350 max-width=340px")
                # The scale control now lives IN the Flow Field panel (its DOLLARS /
                # SKEW % toggle). This select is kept, hidden, as the state HOLDER:
                # every reader already goes through np_mode_sel.value and the
                # persist-and-repaint path hangs off its on_value_change, so the
                # toggle sets this and one code path still owns the change. Two
                # VISIBLE controls for one setting would be the real problem.
                np_mode_sel = ui.select(dict(NET_PREM_MODES), value=_np_mode0,
                                        label="Scale").props(
                    "dense options-dense").classes("w-36")
                np_mode_sel.set_visibility(False)
                ui.space()
                np_count_lbl = ui.label("").classes(f"text-xs {MUTED}")
                # ⚠ MEASURED, because the plan predicted otherwise: ``dense
                # flat`` + the filled BTN token is NOT a contradiction — Quasar
                # adds no background of its own when ``color`` is None, so
                # ``flat`` never touched the Tailwind fill and both spellings
                # render rgb(23,30,57). What the kit really changes here is
                # ``dense``: padding 4px → 16px, so the three go 69/107/63 →
                # 93/131/87 wide at an unchanged 34px tall, in a wrapping row
                # with no overflow either way.
                np_all_btn = kit.button(
                    "Select all",
                    tooltip="Tick every symbol in the group you are on. Other "
                            "groups' selections are left alone — use \"Only this "
                            "group\" to drop them.")
                np_only_btn = kit.button(
                    "Only this group",
                    tooltip="Unplot everything outside the group tab you are on. "
                            "The tab filters the tick-boxes, not the chart — so "
                            "symbols ticked in another group keep plotting until "
                            "you drop them here.")
                np_clear_btn = kit.button("Clear all")
            # One checkbox per symbol, all built up front and toggled by VISIBILITY
            # per group — so the group tab filters what you SEE without touching what
            # is plotted (tick $SPX on Indices, switch to Sectors, tick XLK: both plot).
            with ui.row().classes("items-center gap-x-3 gap-y-0 flex-wrap w-full"):
                for _g in NET_PREM_GROUPS:
                    for _sym in _g["symbols"]:
                        _cb = ui.checkbox(_sym, value=_sym in _np_seed)
                        # One fixed hex per symbol from a 28-entry map = a finite
                        # palette, so an arbitrary-value class is Tailwind-first legal.
                        _cb.props("dense").classes(
                            f"text-xs text-[{net_prem_color(_sym)}]")
                        np_boxes[_sym] = _cb
            # The publisher-health line lives HERE rather than in the shared bottom
            # strip: it is about the SERVICE, not the chart, it is view-specific, and
            # the strip already merges three sources into one tiny overlay.
            np_status_lbl = ui.label("").classes(f"text-xs {MUTED}")

    state["netprem_sel"] = [s for s in net_prem_symbols() if s in _np_seed]

    # The collector status + detail strip is rendered as a TINY overlay pinned to the
    # bottom-right of the heatmap panel (created inside the chart row below), so it no
    # longer takes a full row above the charts. status_lbl / detail_lbl are created
    # there; the repaint helpers here reference them (resolved at call time).

    # Three independent sources feed the detail strip (collector status, the per-view
    # summary, the refresh countdown); unify them behind one state dict + repaint fn.
    # ``countdown`` is the page's OWN next enqueue, so a render that never
    # enqueues has none to show — status_strip_text drops the part for a non-int
    # and the collector's own last/next scan times still render.
    strip_state = {"status": None, "summary": "",
                   "countdown": state.get("countdown", 120) if _may_enqueue
                   else None}

    def _repaint_strip():
        detail_lbl.text = status_strip_text(strip_state["status"], strip_state["summary"],
                                            strip_state["countdown"])

    def _set_summary(text):
        strip_state["summary"] = text or ""
        _repaint_strip()

    with page_col:
        # Persistent panels: the Highcharts elements are created ONCE and updated in
        # place on every repaint (Highcharts diffs the new options) — rebuilding them
        # each time would flash. Message labels are toggled via set_visibility. Column
        # flex weights are set per-render from the fixed _STRIKE_HEAT_SPLIT (bars full
        # width on the panel views).
        # gap-0: bars + heatmap sit flush (no inter-panel gap). w-[calc(100%+1rem)] makes
        # the row 1rem wider than the content box so it extends INTO (and fills) the content
        # column's p-4 right padding — the heatmap's right edge then reaches the window edge.
        # (A negative right margin does NOT widen a full-width flex item, so calc-width is
        # used instead; the 1rem lands inside the parent's padding → never a horizontal scroll.)
        chart_row = ui.row().classes(
            "w-[calc(100%+1rem)] no-wrap gap-0 items-start relative gamma-xhair-row")
        with chart_row:
            chart_box = ui.column().classes(f"min-w-0 {_INIT_FLEX['chart']}")
            with chart_box:
                # chart_plot can switch kind. Highcharts'
                # chart.update() leaks plotLines/colorAxis across a type switch, so the
                # element lives in its own container and is RECREATED on kind-change
                # (see _set_chart); same-kind repaints update in place (flicker-free).
                chart_plot_box = tour_mark(ui.column().classes("w-full q-gutter-none"), family, "gamma-chart")
                with chart_plot_box:
                    state["chart_el"] = ui.highchart(_empty_fig(), extras=["heatmap", "coloraxis"]).classes("w-full")
                # Seeded from the SAME figure the element was created with, so the
                # first real paint can't spuriously recreate it.
                state["chart_kind"] = chart_kind(_empty_fig())
                # The Flow + Net Prem console panels. ONE persistent ui.html whose
                # .content is swapped per repaint — the rings.py / regime_mix.py
                # idiom. It lives inside chart_box because both views already run
                # full width with the heatmap hidden (_apply_flex(term=True)).
                panel_el = tour_mark(ui.html("").classes("w-full"), family, None, "net-premium-flow-chart")
                panel_el.set_visibility(False)
                # ⚠ The wording follows the ORIGIN, not the code path: a pinned
                # public screen has no Symbol box and no Refresh button, so the
                # private page's advice would name two controls that are not
                # there. See no_snapshot_text / no_spot_text.
                chart_msg = kit.empty(no_snapshot_text(_may_enqueue))
            heatmap_box = tour_mark(ui.column().classes(f"min-w-0 {_INIT_FLEX['heat']}"), family, "gamma-heatmap")
            with heatmap_box:
                # Created with the heatmap init fig so the press-and-hold-tooltip load
                # hook is installed at creation (load fires once); updated in place after.
                heat_plot = ui.highchart(_heat_init_fig(), extras=["heatmap", "coloraxis"]).classes("w-full")
                # 0-DTE hedge-pressure track, directly UNDER the heatmap and sharing its
                # time categories. Its own element because pressure is in DOLLARS while
                # the heatmap's y-axis is STRIKE (and is pixel-aligned to the bar chart),
                # so it cannot share that axis. Hidden unless the symbol has a 0-DTE book.
                hedge_plot = ui.highchart(hedge_figure([], [])).classes("w-full")
                hedge_plot.set_visibility(False)
                hedge_lbl = ui.label("").classes("opacity-70 text-[10px] text-right w-full")
                hedge_lbl.set_visibility(False)
                heat_msg = kit.empty("")
        under.mount()                   # the well and the ridge plot, full width

        # Tiny status strip BELOW the charts, right-aligned: the collector status WORD
        # (colored) + the neutral detail (last/next scan + refresh countdown + per-view
        # summary). Sits under the charts so it never collides with the time-axis labels.
        with tour_mark(ui.row().classes("w-full justify-end items-baseline gap-2 text-[10px] "
                                        "leading-none opacity-90 -mt-1"), family, "gamma-status"):
            status_lbl = ui.label("").classes("font-medium")
            detail_lbl = ui.label("").classes("opacity-70")

        # Long-form guide to the three 0-DTE projection overlays (outline bars, the
        # Proj. flip line, the hedge-pressure panel) — collapsed, so it costs nothing
        # until asked for. It lives ON the page rather than only in the nav hover
        # tooltip because that tooltip is pointer-events:none and clips to the space
        # under its nav item, which cuts a guide this long off mid-sentence with no way
        # to scroll. Same text as the hover guide (one constant in page_help).
        with tour_mark(ui.expansion("How to read the 0-DTE close projection"), family, "gamma-projection") \
                .classes("w-full text-xs opacity-80").props("dense"):
            ui.markdown(_page_help.PROJECTION_HELP_MD).classes("text-xs text-left")

        # History picker (BELOW the charts): browse past stored briefings. Pick a date
        # (+ optional slot) and Open regenerates the report from the stored analysis (via
        # the gamma_history command) and opens it in a new tab. Dates come from
        # cache:options:gamma_briefings.
        #
        # Open ENQUEUES ``gamma_history`` (a server-side report build), so the whole
        # row goes on a pinned (public) render — see may_enqueue. The Date and Slot
        # pickers exist only to feed that one button, so leaving them would be a
        # picker that picks nothing.
        if _may_enqueue:
            with ui.row().classes("items-center gap-2 flex-wrap"):
                ui.label("History:").classes("opacity-60 text-sm")
                hist_date = ui.select([], label="Date").props("dense options-dense").classes("w-40")
                hist_slot = ui.select(
                    {"": "All slots", "premarket": "Premarket", "open": "Open",
                     "midday": "Midday", "close": "EOD recap"}, value="") \
                    .props("dense options-dense").classes("w-32")
                hist_open = kit.button(
                    "Open", icon="history",
                    tooltip="Rebuild the stored briefing for the date on the "
                            "left. It opens in a new tab when it is ready.")
                hist_hint = ui.label("").classes("opacity-50 text-xs")
        else:
            hist_date = hist_slot = hist_open = hist_hint = None

    def _current_symbol():
        return (symbol_in.value or "").strip().upper()

    def _sv():
        """The snapshot view this render reads NOW: on the public page, the
        published key of the symbol on screen; elsewhere the fixed one."""
        return snapshot_view(_current_symbol()) if _public else _snap_view

    def _hsym():
        """The symbol whose published history keys to read (None = the private
        page's shared ones)."""
        return _current_symbol() if _public else symbol

    # Track the current flex class per box so each reset removes the previous
    # arbitrary class (else two flex-[…] classes stack). Seeded with _INIT_FLEX —
    # the same constant the boxes above were created with (can't drift).
    flex_cur = dict(_INIT_FLEX)

    def _set_flex_class(box, key, cls):
        box.classes(remove=flex_cur[key], add=cls)
        flex_cur[key] = cls

    def _reflow_charts():
        """Resize the Highcharts panels to their (flex-sized) containers.

        The nicegui-highcharts element measures its width ONCE at mount and has no
        ResizeObserver, and ``chart.update()`` does NOT resize — so after a flex/width
        change the SVG stays frozen at its first-mount width (dead space to the right
        of the panel). Defer one tick so the new flex widths are laid out, then reflow
        all three panels to fill their containers. Null-safe (no-op if a chart isn't
        mounted yet); the next repaint reflows again.

        The HEDGE panel needs this even though its width never changes: it is created
        hidden (a symbol with no 0-DTE book never shows it), so it mounts having
        measured a zero-width container and stays collapsed once shown — measured at
        8px inside a 689px column. Callers must therefore run this AFTER the repaint's
        set_visibility, or the reflow just re-measures zero."""
        @guard
        def _do():
            el = state.get("chart_el")
            ids = [i for i in (getattr(el, "id", None), heat_plot.id, hedge_plot.id)
                   if i]
            if ids:
                ui.run_javascript(";".join(f"getElement({i})?.chart?.reflow()" for i in ids))
        ui.timer(0.05, _do, once=True)

    def _apply_flex(n_cols, term=False):
        """Set the bar/heatmap column widths (fixed _STRIKE_HEAT_SPLIT split), then
        reflow so the panels fill their containers. ``term`` → full width (no heatmap)."""
        if term:
            _set_flex_class(chart_box, "chart", flex_class(1))
            _set_flex_class(heatmap_box, "heat", flex_class(0, grow2=0, basis="0px"))
            heatmap_box.set_visibility(False)
            _reflow_charts()
            return
        heatmap_box.set_visibility(True)
        bar_w, heat_w = _STRIKE_HEAT_SPLIT
        _set_flex_class(chart_box, "chart", flex_class(bar_w))
        _set_flex_class(heatmap_box, "heat", flex_class(heat_w))
        _reflow_charts()

    # Inline wait for the chart region: a symbol change refetches a ~1.5 MB
    # snapshot, and until it lands the panels still show the PREVIOUS symbol,
    # which is worse than showing nothing — it looks like live data for a
    # symbol you are no longer on.
    chart_busy = _busy.build_busy(chart_row, "Loading…")

    def _set_chart(fig):
        """Paint chart_plot: update in place when the chart KIND is unchanged
        (the common bar->bar repaint, flicker-free), but RECREATE the element when
        the kind changes so stale
        plotLines/colorAxis/yAxis config from the previous figure doesn't leak
        through Highcharts' merge-based update. See ``chart_kind`` for why the
        identity is NOT just ``chart.type``."""
        kind = chart_kind(fig)
        if state.get("chart_kind") != kind:
            chart_plot_box.clear()
            with chart_plot_box:
                state["chart_el"] = ui.highchart(fig, extras=["heatmap", "coloraxis"]).classes("w-full")
            state["chart_kind"] = kind
        else:
            _set_figure(state["chart_el"], fig)
        return state["chart_el"]

    def _np_current():
        """The plotted symbols, in group order, derived from the checkboxes.

        Total by construction — it filters a KNOWN symbol list rather than
        ordering a caller-supplied one, so nothing here can raise on an
        unrecognised name."""
        return [s for s in net_prem_symbols() if np_boxes[s].value]

    def _paint_np_status():
        """Recompute the publisher-health line from the cached payload.

        Driven by the 1 s ``_tick`` as well as by repaints, because staleness is
        a function of the CLOCK, not of any cache version — and the one failure
        this line exists to report is exactly the one that stops every version
        bump. If it were only recomputed on a repaint, a whole-service outage
        would freeze it at "updated 5:20 PM" forever and the reader would never
        see "check the options service". Pure over state the page already holds:
        no bus read, no I/O."""
        import datetime as _dt
        payload = state.get("netprem")
        payload = payload if isinstance(payload, dict) else None
        # net_prem_status_text renders the payload's own error verbatim.
        np_status_lbl.text = net_prem_status_text(
            payload, _dt.datetime.now(_dt.timezone.utc))

    def _show_panel(html, kind, payload, uid):
        """Swap the console panel's markup in and (re)bind its client-side scrub.

        The fragment is replaced wholesale, so the listeners bound by the script
        go with the old DOM — there is nothing to unbind. The script is deferred
        one tick because ``el.content`` is applied on the client asynchronously:
        run immediately, it would bind to the PREVIOUS fragment's nodes (or to
        none at all on the first paint) and the panel would sit inert.
        """
        panel_el.content = html
        panel_el.set_visibility(True)
        state["chart_el"].set_visibility(False)
        heat_plot.set_visibility(False)
        hedge_plot.set_visibility(False)
        hedge_lbl.set_visibility(False)
        heat_msg.set_visibility(False)
        chart_msg.set_visibility(False)
        _apply_flex(0, term=True)          # full width, no heatmap panel
        # Both scripts are deferred to the SAME tick: el.content is applied on
        # the client asynchronously, so binding immediately would attach to the
        # previous fragment's nodes (or to none at all on the first paint).
        # toggle_js runs even without a scrub payload — the scale toggle exists
        # in the empty state too, and must stay clickable there.
        scripts = [s for s in (_oi.bind_js(uid, payload) if kind == "oi"
                               else _fx.scrub_js(uid, kind, payload),
                               _fx.toggle_js(uid) if kind == "field" else "")
                   if s]
        if scripts:
            @guard
            def _bind():
                for script in scripts:
                    ui.run_javascript(script)
            ui.timer(0.05, _bind, once=True)

    def _hide_panel():
        """Return the row to the Highcharts elements (every non-panel view)."""
        panel_el.set_visibility(False)

    def _render_net_prem():
        """Paint the Net Prem view as the Flow Field console panel."""
        payload = state.get("netprem")
        payload = payload if isinstance(payload, dict) else {}
        series = payload.get("series")
        series = series if isinstance(series, dict) else {}
        sel = state["netprem_sel"]
        mode = np_mode_sel.value
        mode = mode if mode in NET_PREM_MODES else "dollars"

        # Reuse the existing, well-tested readers: _np_selected guards the
        # persisted selection, _np_rows drops unreadable rows per symbol, and
        # net_prem_value applies the mode. The panel only changes how this is
        # DRAWN — the data path underneath is untouched.
        picked = _np_selected(sel)
        rows_by = {}
        for sym in picked:
            # A point with no value in this mode is SKIPPED, and that can never
            # hide an interior gap. The stored premiums are the DAY'S volume at
            # the current mark (build_series accumulates nothing downstream).
            # They rise and FALL with marks, but day volume never falls, so once
            # call+put exceeds 0 it stays above 0 for the rest of the session.
            # An unreportable skew point is therefore only ever possible in a
            # LEADING run, before anything traded — skipping trims a meaningless
            # prefix and cannot connect a line across a hole. (All marks going
            # unusable at once would break this; nothing else does.)
            pairs = [(ts, value) for ts, row in _np_rows(series, sym)
                     if (value := net_prem_value(row, mode)) is not None]
            if pairs:
                rows_by[sym] = pairs
        html, scrub = _fx.field_panel(rows_by, picked, NET_PREM_COLORS,
                                      mode, "fxfield")
        _show_panel(html, "field", scrub, "fxfield")
        # net_prem_summary_text already folds in the mode-aware "no data yet"
        # names (it shares net_prem_missing's definition), so the header can
        # never disagree with what the chart draws.
        _set_summary(net_prem_summary_text(series, sel, mode))
        _paint_np_status()
        np_count_lbl.text = f"Selected: {len(sel)}"

    def _render_view():
        """Paint the active view from the cached snapshot (no fetch, no teardown).

        The Highcharts elements persist across repaints and are updated in place
        (via _set_figure / _set_chart) so the charts don't flicker."""
        under.paint(view_toggle.value, state["snap"], state.get("hist"), heat.value.value)
        _gf.paint_note(fut_note, state["snap"], view_toggle.value)
        if view_toggle.value == "Net Prem":
            # Handled BEFORE the no-snapshot early return: this view is
            # symbol-INDEPENDENT (it reads its own cache key), so it must paint
            # even when no gamma snapshot has been cached for the current symbol.
            _render_net_prem()
            return
        _hide_panel()
        snap = state["snap"]
        if not snap:
            state["chart_el"].set_visibility(False)
            heat_plot.set_visibility(False)
            hedge_plot.set_visibility(False)
            hedge_lbl.set_visibility(False)
            heat_msg.set_visibility(False)
            chart_msg.text = (_public_text() if _public
                              else no_snapshot_text(_may_enqueue))
            chart_msg.set_visibility(True)
            _set_summary("")
            return
        chart_msg.set_visibility(False)

        view = view_toggle.value
        spot = snap.get("spot")
        if _gf.hides_view(snap, view):      # no flow or term data for a future
            chart_msg.text = _gf.unavailable_text(snap, view)
            chart_msg.set_visibility(True)
            _set_summary("")
            return
        if view == _oi.VIEW:
            # One fragment, like Flow: the strike by expiry map and its ladder.
            html, mdl = _oi.panel(snap.get("term"), spot, snap.get("symbol"), "oimap")
            _show_panel(html, "oi", mdl, "oimap")
            _set_summary(_oi.summary(mdl))
            return
        if view == "Flow":
            # Premium Divergence console panel — the call/put ribbon, the strike
            # ladder and the readout rail, full width (no heatmap). A raw ui.html
            # fragment rather than a Highcharts figure; see flow_panels.
            # ``session_dte`` is the tenor the SERIES was collected against;
            # ``dte`` is the live chain's and describes right now. They agree
            # during market hours and diverge the moment the page outlives its
            # session — over a weekend the panel shows Friday's 0DTE-dominated
            # series while the live read says 2DTE. Falls back to ``dte`` for a
            # snapshot published before options_svc carried the new field.
            _sdte = snap.get("session_dte")
            html, scrub = _fx.divergence_panel(
                snap.get("flow") or [], snap.get("prem_ladder") or [],
                snap.get("symbol") or _current_symbol(),
                _fx.dte_label(snap.get("dte") if _sdte is None else _sdte),
                "fxdiv")
            _show_panel(html, "div", scrub, "fxdiv")
            _set_summary(flow_summary_text(snap.get("flow")))
            return

        entry = (snap.get("views") or {}).get(view) or {}
        data = view_data(entry)         # per-strike maps, float keys again
        view_spot = data.get("spot") or spot
        if not isinstance(view_spot, (int, float)):
            # No usable underlying price (e.g. market closed / sparse off-hours
            # chain) — the near-spot bar/heatmap window can't be computed. Show a
            # message instead of crashing on the spot*pct band math.
            state["chart_el"].set_visibility(False)
            heat_plot.set_visibility(False)
            hedge_plot.set_visibility(False)
            hedge_lbl.set_visibility(False)
            heat_msg.set_visibility(False)
            sym = snap.get("symbol") or _current_symbol()
            chart_msg.text = no_spot_text(sym, _may_enqueue)
            chart_msg.set_visibility(True)
            _set_summary("")
            return
        summary = {**(entry.get("summary") or {}), "strike_count": data.get("strike_count")}
        flip = entry.get("flip")
        walls = entry.get("walls") or []

        # History rows first (index-6 grid dict needs its keys re-floated too): the
        # intraday spot path (index 1) feeds the shared y-range below.
        _raw = (state.get("hist") or {}).get(view)   # shared per version: one build
        rows = _gfig.rows(_raw, refloat_rows)
        spot_path = [r[1] for r in rows if len(r) > 1 and isinstance(r[1], (int, float))]

        # One shared strike range so the bar chart and the intraday heatmap line up
        # vertically (axis alignment). Spans the FIXED ±n_side-strike window around
        # spot (consistent bar/cell count + size through the day), then widened to
        # include the intraday spot path so the heatmap's price line isn't clipped
        # when price drifted out of that window.
        _strikes = bars_from_gex(data, view_spot)["strikes"]
        # Value, marks, scale and frame: ONE set of keywords, ONE range, both panels.
        _hk = heat.read(data["gex"], rows, _strikes, entry)
        yr = heat_yrange(_strikes, view_spot, spot_path, _hk["frame"], _hk["half"])
        if not show_no_greeks(entry, state["chart_el"], chart_msg, snap.get("symbol") or _current_symbol(), _set_summary):
            _set_chart(clock.timed("bar", bar_figure)(data, view_spot, view=view, walls=walls, flip=flip,
                                  yrange=yr, basis=heat.basis(rows), **_hk))
            state["chart_el"].set_visibility(True)
            _set_summary(summary_text(summary, _view_label(view)))

        if rows:
            # The view's projected afternoon; the hedge panel below shares it.
            forward = (state.get("fwd") or {}).get(view)
            _legend = {}
            _set_figure(heat_plot, clock.timed("heat", _gfig.figure)(
                heatmap_figure, _raw, rows, view, _legend, renew_contour_builds, yrange=yr, forward=forward, walls=walls, spot=view_spot,
                flip=flip, levels=entry.get("levels"),
                show_tracks=bool(tracks_sw.value), spot_style=spot_style_sel.value,
                spot_interval=spot_int_sel.value,
                projected_flip=snap.get("projected_flip"), **_hk))
            heat.show_legend(view, _legend)
            # The hedge panel is its own element under the heatmap, so their
            # horizontal alignment is entirely this wiring's job: SAME categories
            # (the projected afternoon widens the axis) and the heatmap rows' ts
            # (a minute with no 0-DTE book is absent from hedge_history, and by
            # row position every later bar would sit a column early).
            _hedge = snap.get("hedge_history") or []
            _cats = heatmap_categories(rows, forward)
            _col_ts = [r[0] for r in rows]
            _has_hedge = bool(hedge_points(_hedge, _col_ts)) and not _gf.is_future(snap)
            if _has_hedge:
                _set_figure(hedge_plot,
                            hedge_figure(_hedge, _cats, col_ts=_col_ts))
                hedge_lbl.set_text(hedge_summary_text(_hedge))
            hedge_plot.set_visibility(_has_hedge)
            hedge_lbl.set_visibility(_has_hedge)
            heat_plot.set_visibility(True)
            heat_msg.set_visibility(False)
        else:
            heat_plot.set_visibility(False)
            hedge_plot.set_visibility(False)
            hedge_lbl.set_visibility(False)
            heat_msg.text = "No intraday snapshots yet (history collector not running)."
            heat_msg.set_visibility(True)
        _apply_flex(len(rows))

        if view == "DEX":
            # Fold the 0-DTE hedge-pressure into the bottom-right status strip (no
            # separate tiles row) so Delta has no extra line.
            _set_summary(strip_state["summary"] + "  ·  "
                         + dex_hedge_suffix(entry.get("hedge")))
    _render_view = clock.timed("figures", _render_view)   # every caller below

    @guard
    def _request_refresh():
        if not _may_enqueue:
            # A pinned (public) render never enqueues — see may_enqueue. The
            # control that reaches here is not built on such a page either; this
            # is the belt to that braces, and it also covers the hand-off path,
            # which no "is the button there?" check can reach.
            return
        sym = _current_symbol()
        if not sym:
            # VALIDATION, so it belongs under the field that is wrong, not in a
            # toast the reader has to trace back to a control.
            kit.symbol_error(symbol_in, "Enter a symbol first.")
            return
        kit.symbol_error(symbol_in, None)
        bus_client.request("options", {"type": "gamma_refresh", "args": {"symbol": sym}})
        clock.start("symbol")   # ends when the refreshed snapshot is drawn
        # No toast: the scrim over the chart row says "Loading SPY…" for exactly
        # as long as the wait lasts, which a toast cannot.
        chart_busy.show(f"Loading {sym}…")
        state["countdown"] = 120

    @guard
    def _auto_refresh():
        if not _may_enqueue:
            # Belt to the braces of the timer that is never scheduled — see
            # may_enqueue. Every enqueue site in this page opens the same way, so
            # the gate is provable from the source rather than from the wiring.
            return
        # Fetch-free on the page side: enqueue a refresh for the current symbol;
        # the service recomputes + republishes and the version-poll repaints.
        # SKIPPED on Net Prem, which reads its own cache key and never touches
        # the gamma snapshot — enqueueing there costs the options service a full
        # option-chain fetch + GammaEngine compute for a result this view
        # discards. (Safe only because _tick now owns the status refresh; this
        # enqueue used to be its accidental driver.)
        if view_toggle.value == "Net Prem":
            state["countdown"] = 120
            return
        sym = _current_symbol()
        if sym:
            bus_client.request("options", {"type": "gamma_refresh", "args": {"symbol": sym}})
        state["countdown"] = 120

    @guard
    def _tick():
        state["countdown"] = state.get("countdown", 120) - 1
        if state["countdown"] < 0:
            state["countdown"] = 120
        strip_state["countdown"] = state["countdown"] if _may_enqueue else None
        _repaint_strip()
        if _public:
            _paint_public_line()      # "asking…" ages into its answer by the clock
        if view_toggle.value == "Net Prem":
            # Staleness is a clock function — see _paint_np_status.
            _paint_np_status()

    @guard_async
    async def _maybe_repaint(version):
        if not _reads_snap:
            return              # nothing on screen comes from it — see reads_snapshot
        # Repaint only when the bus cache version changes (the service bumps it
        # when a requested gamma_refresh finishes). The version compare is done by
        # the caller off the cheap :ver probe; the actual snapshot payload
        # (cache:options:gamma is ~0.4 MB since the history split — still a blocking
        # GET + JSON parse, and the visible view's history follows it) is read
        # OFF the event loop via run.io_bound so it never blocks other clients.
        if version == seen["gamma"] or state.get("fetching"):
            # Unchanged, or a prior big read is still in flight — don't stack them.
            return
        seen["gamma"] = version
        state["fetching"] = True
        try:
            snap = await run.io_bound(clock.timed("snap", bus_client.read_shared), _sv()) or None
        finally:
            state["fetching"] = False
        # Only adopt a snapshot for the symbol currently selected — a foreign
        # publish (e.g. the service's one-shot $SPX startup refresh) must NOT
        # revert the displayed symbol out from under the user.
        want = _current_symbol()
        if snap and want and (snap.get("symbol") or "").upper() != want:
            return
        state["snap"] = snap
        # A new snapshot means new history rows; drop the per-view cache and pull
        # back only the view actually on screen.
        state["hist"], state["fwd"] = {}, {}
        await _load_history(view_toggle.value)
        _render_view()
        chart_busy.hide()
        await clock.report(ui.run_javascript, lambda: bus_client.read_meta(_sv())[1])

    async def _load_history(view):
        """Fetch ``view``'s history rows off-loop, once per gamma version.

        Mirrors _maybe_repaint_netprem: separate key, own in-flight guard, big read
        via run.io_bound. Cached in state["hist"] so flipping back to a view the
        user has already seen costs nothing."""
        if not _reads_snap:
            return              # the history keys are the snapshot's companions
        if not view or view in (state.get("hist") or {}) or state.get("hist_fetching"):
            return
        state["hist_fetching"] = True
        try:
            payload = await run.io_bound(clock.timed("hist", bus_client.read_shared),
                                         history_key(view, _hsym()))
        finally:
            state["hist_fetching"] = False
        sym = (state.get("snap") or {}).get("symbol")
        state.setdefault("hist", {})[view] = history_rows(payload, sym)
        state.setdefault("fwd", {})[view] = history_forward(payload, sym)

    @guard_async
    async def _maybe_repaint_netprem(version):
        # Same shape as _maybe_repaint: version-gated, with its OWN in-flight
        # guard, and the payload (~500 KB) read OFF the event loop. Repaint only
        # when this view is showing — the other views don't read it, and the
        # cached payload is already up to date for when the user switches over.
        if version == seen["netprem"] or state.get("np_fetching"):
            return
        seen["netprem"] = version
        state["np_fetching"] = True
        try:
            state["netprem"] = await run.io_bound(clock.timed("netprem", bus_client.read_shared),
                                                  "options:net_premium")
        finally:
            state["np_fetching"] = False
        if view_toggle.value == "Net Prem":
            _render_view()

    def _paint_status(st):
        """Paint the collector status bar from a gex_status view dict (or None)."""
        st = st or {}
        label = st.get("status_label") or "Collector status unknown"
        color = st.get("status_color") or "#666666"
        status_lbl.text = label
        # Reactive: the status bar repaints on every version-poll, so remove the full
        # status-class set before adding the new one (prevents color accumulation).
        status_lbl.classes(remove=_ALL_STATUS, add=status_color_class(color))
        strip_state["status"] = st
        _repaint_strip()

    @guard
    def _maybe_repaint_status(version):
        # Fetch-free: re-read + repaint the status bar only when the bus cache
        # version changes (the service republishes it every scheduler tick).
        if version == seen["status"]:
            return
        seen["status"] = version
        _paint_status(bus_client.read("options:gex_status"))

    @guard
    def _request_explain():
        if not _may_enqueue:
            return                        # see may_enqueue — no button either
        sym = _current_symbol()
        if not sym:
            kit.symbol_error(symbol_in, "Enter a symbol first.")
            return
        kit.symbol_error(symbol_in, None)
        bus_client.request("options", {"type": "gamma_explain", "args": {"symbol": sym}})
        # The button holds its own spinner until _watch_explain opens the tab (or the
        # kit's backstop gives it back): nothing HERE repaints, so no scrim, no toast.
        kit.set_busy(explain_btn)

    @guard
    def _watch_explain(version):
        if not _may_enqueue:
            # These three watchers exist to open the result of a click THIS page
            # made. With no button there is no click of ours to complete — and
            # the version still moves, because the OWNER can click Explain on the
            # private app. Left wired, one private click would pop a tab in every
            # anonymous visitor browser, pointed at a route the live process does
            # not even serve.
            return
        # The initial version was captured at render time, so any change here is a
        # fresh, user-requested infographic → open it in a new browser tab. The
        # /options/explain route serves the cached standalone HTML (raw, so its own
        # CSS/fonts apply). ?v= busts the browser cache so each click shows the latest.
        if version is None or version == seen["explain"]:
            return
        seen["explain"] = version
        kit.set_busy(explain_btn, False)
        _shell.navigate_to(f"/options/explain?v={version}", new_tab=True)

    @guard
    def _request_analyze():
        if not _may_enqueue:
            # gamma_analyze is a PAID Claude call — see may_enqueue.
            return
        bus_client.request("options", {"type": "gamma_analyze"})
        # ⚠ The one place on this page where a second click is real money: this
        # is a PAID Claude call with no rate limit in front of it. Holding the
        # button until the answer lands is the rate limit.
        kit.set_busy(analyze_btn)

    @guard
    def _watch_analyze(version):
        if not _may_enqueue:
            return                        # see _watch_explain
        # Mirrors _watch_explain: the service ran gamma_analyze (called Claude +
        # rendered the HTML) and bumped the version → open the result in a new browser
        # tab. /options/analyze serves the cached standalone HTML raw (so its own CSS
        # applies). ?v= busts the browser cache so each click shows the latest.
        if version is None or version == seen["analyze"]:
            return
        seen["analyze"] = version
        kit.set_busy(analyze_btn, False)
        _shell.navigate_to(f"/options/analyze?v={version}", new_tab=True)

    def _refresh_history_dates(payload):
        if hist_date is None:
            return                        # no History row on a pinned render
        dates = history_dates(payload)
        hist_date.options = dates
        if dates and hist_date.value not in dates:
            hist_date.value = dates[0]        # default to the newest
        hist_date.update()
        hist_hint.text = f"{len(dates)} day(s) stored" if dates else "no history yet"

    @guard
    def _open_history():
        if not _may_enqueue:
            return                        # see may_enqueue — no picker either
        d = hist_date.value
        if not d:
            # An OUTCOME, not validation: nothing the reader typed is wrong —
            # the service has stored no briefing to open. There is no field to
            # put it under, so it is the page's one toast.
            kit.toast("warn", "No stored briefings to view yet.")
            return
        bus_client.request("options", {"type": "gamma_history",
                                       "args": {"date": d, "slot": hist_slot.value or None}})
        kit.set_busy(hist_open)

    @guard
    def _watch_history(version):
        if not _may_enqueue:
            return                        # see _watch_explain
        # options_svc regenerated the history report → open it in a new tab (mirrors
        # _watch_analyze). /options/gamma-history serves the cached HTML raw.
        if version is None or version == seen.get("history"):
            return
        seen["history"] = version
        kit.set_busy(hist_open, False)
        _shell.navigate_to(f"/options/gamma-history?v={version}", new_tab=True)

    if hist_open is not None:
        hist_open.on_click(_open_history)

    _SCHED_VIEWS = {s: f"options:gamma_analyze_{s}" for s in sched_btns}
    # _SCHED_VIEWS above is empty on a pinned render, because sched_btns is (see
    # the Briefings block) — and polled_views omits the same four for the same
    # reason, from the pin rather than from the dict. The poll test drives both
    # and asserts they agree.
    _poll_views = polled_views(symbol, view)
    _sched_state = {s: {"ver": None, "date": None, "applied": None} for s in sched_btns}
    _sync_sched_btns = (lambda versions: sync_sched_buttons(   # noqa: E731
        sched_btns, _SCHED_VIEWS, _sched_state, _sched_titles, versions, bus_client.read))

    @guard_async
    async def _poll():
        # One coalesced 2s tick: read all view versions in a single pipelined
        # round-trip (cheap :ver counters, no payload deserialize — these stay ON
        # the event loop) and dispatch only the views that changed. Only the big
        # gamma snapshot fetch (~0.4 MB, 2026-11-15) is moved off-loop, inside _maybe_repaint;
        # the small status/explain/analyze/sched payloads stay inline.
        # The probe LIST is polled_views(...) — pure, and a strict subset on a
        # pinned render. The dispatch below reads the same two flags, so a key
        # this indexes and that list omits is a KeyError, not a silent read.
        if _public:
            # The probe list follows the symbol on screen.
            probe = polled_views(_current_symbol(), None, public=True, family=family)
            v = bus_client.read_versions(probe)
            await _maybe_repaint(v[_sv()])
            await _maybe_repaint_netprem(v.get("options:net_premium"))
            _maybe_repaint_status(v["options:gex_status"])
            if v[_pg.STATUS_VIEW] != seen.get("pub_status"):
                seen["pub_status"] = v[_pg.STATUS_VIEW]
                pub["status"] = bus_client.read(_pg.STATUS_VIEW)
                _paint_public_line()
            return
        v = bus_client.read_versions(_poll_views)
        if _reads_snap:
            await _maybe_repaint(v[_snap_view])
        await _maybe_repaint_netprem(v["options:net_premium"])
        _maybe_repaint_status(v["options:gex_status"])
        if _may_enqueue:
            _watch_explain(v["options:gamma_explain"])
            _watch_analyze(v["options:gamma_analyze"])
            _sync_sched_btns(v)
            if v["options:gamma_briefings"] != seen.get("briefings"):
                seen["briefings"] = v["options:gamma_briefings"]
                _refresh_history_dates(bus_client.read("options:gamma_briefings"))
            _watch_history(v["options:gamma_history"])

    def _set_symbol(sym):
        """Point the dropdown at ``sym`` (adding it to the options if the universe
        doesn't list it). Caller wires on_value_change AFTER the initial set so
        this programmatic sync doesn't enqueue a spurious refresh."""
        if not sym:
            return
        if sym not in symbol_in.options:
            symbol_in.options = {**kit.symbol_choices(symbol_in.options),
                                 **kit.symbol_choices([sym])}
        symbol_in.value = sym
        symbol_in.update()

    @guard
    def _on_symbol_change():
        # Selecting a symbol switches to it immediately (no need to click Refresh
        # now) and keeps the cache in lockstep with the dropdown.
        _request_refresh()

    # ── the public page's pick, renewal, line and stamp ──
    def _public_text():
        return public_status_text(
            _current_symbol(), pub["status"], pub["sent_at"],
            _dt.datetime.now(_dt.timezone.utc), bool(state.get("snap")),
            limited=pub["limited"], failed=pub["failed"])

    def _paint_public_line():
        if pub_line is not None:
            pub_line.text = _public_text()
            if not state.get("snap") and chart_msg.visible:
                chart_msg.text = pub_line.text

    def _ask_public(sym):
        """Send the one public write for ``sym``; record how it went."""
        if not _public:
            return
        try:
            bus_client.request_public_gamma(sym)
            pub["sent_at"] = _dt.datetime.now(_dt.timezone.utc)
            pub["failed"] = False
        except Exception:  # noqa: BLE001 - worded for the visitor, logged for us
            log.warning("public gamma request for %s failed", sym, exc_info=True)
            pub["failed"] = True

    @guard_async
    async def _public_switch(sym, *, counted=True):
        """Show ``sym``: ask for it live (a pick counts against this visitor's
        hourly limit; the first load does too), then draw whatever its
        published keys hold now. The version-poll takes it from there."""
        if not _public or not sym:
            return
        state.update(snap=None, hist={}, fwd={})
        seen["gamma"] = None
        pub.update(limited=False, failed=False, sent_at=None)
        if counted and not LIMITER.allow(_visitor_key):
            pub["limited"] = True
        else:
            _ask_public(sym)
        chart_busy.show(f"Loading {sym}…")
        try:
            ver = await run.io_bound(bus_client.read_version, _sv())
            if ver is None:
                _render_view()          # nothing published yet: the line says why
            else:
                await _maybe_repaint(ver)
        finally:
            chart_busy.hide()
        _paint_public_line()

    @guard_async
    async def _on_public_pick(e):
        sym = _current_symbol()
        if sym and sym in (symbol_in.options or []):
            await _public_switch(sym)

    @guard
    def _public_renew():
        """Keep the symbol on screen live while this page is open. Not counted
        against the visitor's limit; skipped when the pick itself was refused
        by it, so the limit cannot be walked around by waiting."""
        if not _public or pub["limited"]:
            return
        sym = _current_symbol()
        if not sym:
            return
        try:
            bus_client.request_public_gamma(sym)
        except Exception:  # noqa: BLE001
            log.warning("public gamma renewal for %s failed", sym, exc_info=True)

    @guard_async
    async def _public_stamp():
        """The header's Updated stamp, for the key of the symbol on screen."""
        meta = await run.io_bound(bus_client.read_meta, _sv())
        head.stamp.set_visibility(True)
        head.set_stamp(meta[1] if meta else None)

    # Each of these three is None on a pinned render (see may_enqueue), so the
    # wiring is conditional for the same reason the build is.
    for _btn, _handler in ((fetch_btn, _request_refresh),
                           (explain_btn, _request_explain),
                           (analyze_btn, _request_analyze)):
        if _btn is not None:
            _btn.on_click(_handler)

    @guard_async
    async def _on_view_change(e):
        clock.start("tab")      # ends when the clicked view is drawn
        # _sync_np_controls FIRST so the Net Prem block is shown/hidden before the
        # repaint (the checkbox visibility feeds nothing but the eye, but showing a
        # stale block for a frame reads as a glitch).
        _sync_np_controls()
        # ...and the symbol-scoped cluster hides/shows with the same switch.
        _sync_spot_controls()
        # This view's history is its own key — fetch it the first time the user
        # lands on the view (no-op once cached for this gamma version).
        await _load_history(view_toggle.value)
        _render_view()
        await clock.report(ui.run_javascript)

    wire_view_tabs(view_toggle, _on_view_change, view, _public)

    tracks_sw.on_value_change(
        overlay_handler("gamma_level_tracks", bool, _render_view))
    heat.on_change(_render_view, lambda: _sync_spot_controls())

    def _sync_spot_controls():
        # Symbol / Refresh now / Level movement / Spot / Bar all drive the
        # SYMBOL-SCOPED views (the by-strike bars, the heatmap, Flow, Open Interest). Net
        # Prem is symbol-INDEPENDENT — it plots a fixed 28-symbol universe from
        # its own cache key and has no spot overlay — so every one of them is a
        # dead knob there. Hide the cluster rather than leave controls that
        # silently do nothing, the same reasoning that hides Bar for a line spot.
        # Explain / Analyze / Briefings go too: all three report on the SYMBOL in
        # the (now hidden) dropdown, so on Net Prem they would act on a symbol
        # the reader can no longer see or change — worse than a dead knob.
        symbol_scoped = view_toggle.value != "Net Prem"
        # Symbol / Refresh now / Explain / Analyze are None on a pinned render —
        # never built, so there is nothing to show or hide (see may_enqueue).
        for el in (symbol_in, tracks_sw, spot_style_sel, fetch_btn,
                   explain_btn, analyze_btn, briefings_btn):
            if el is not None:
                el.set_visibility(symbol_scoped)
        # Bar size is meaningless for a line — hide it rather than leave a control
        # that silently does nothing.
        spot_int_sel.set_visibility(
            symbol_scoped and spot_style_sel.value != "line")
        heat.sync(view_toggle.value, (spot_style_sel, spot_int_sel))

    spot_style_sel.on_value_change(overlay_handler(
        "gamma_spot_style", str, lambda: (_sync_spot_controls(), _render_view())))
    spot_int_sel.on_value_change(
        overlay_handler("gamma_spot_interval", int, _render_view))
    _sync_spot_controls()

    def _sync_np_controls():
        """Show the Net Prem block only on that view, and only the active group's
        checkboxes within it (the selection itself is untouched — see np_boxes)."""
        on = view_toggle.value == "Net Prem"
        np_box.set_visibility(on)
        active = np_group_tabs.value
        for g in NET_PREM_GROUPS:
            visible = on and g["key"] == active
            for sym in g["symbols"]:
                np_boxes[sym].set_visibility(visible)

    @guard
    def _on_np_group(e):
        # Filters which checkboxes are SHOWN; the plotted set is unchanged, so
        # there is nothing to repaint.
        app_settings.set("gamma_netprem_group", e.value)
        _sync_np_controls()

    def _np_commit():
        """Adopt the checkbox state as the plotted selection, persist, repaint."""
        state["netprem_sel"] = _np_current()
        app_settings.set("gamma_netprem_symbols", state["netprem_sel"])
        _render_view()

    @guard
    def _on_np_symbol():
        if state.get("np_bulk"):
            return          # a bulk set (Clear all) commits once at the end
        _np_commit()

    @guard
    def _on_np_mode(e):
        app_settings.set("gamma_netprem_mode", e.value)
        _render_view()

    @guard
    def _on_panel_mode(e):
        """The Flow Field panel's scale toggle, arriving via ``emitEvent``.

        Writes through the hidden select so the persist + repaint path stays
        single-source (``_on_np_mode`` fires on the value change).

        ``e.args`` is BROWSER input — it is persisted to settings.json and read
        back on the next page build, so it is normalized against the known keys
        before it reaches ``app_settings``. It also arrives as a bare string or
        as a one-element list depending on how emitEvent was called, so both
        shapes are unwrapped rather than assumed.
        """
        raw = e.args
        if isinstance(raw, (list, tuple)):
            raw = raw[0] if raw else None
        mode = _fx.normalize_mode(raw if isinstance(raw, str) else None)
        if mode != np_mode_sel.value:
            np_mode_sel.value = mode          # -> _on_np_mode -> persist+repaint

    ui.on(_fx.MODE_EVENT, _on_panel_mode)

    def _np_bulk_set(keep):
        """Set every checkbox to ``keep(symbol)``, then commit ONCE.

        Latched so 28 programmatic value sets don't fire 28 repaints. ``keep`` is
        called for a symbol before that symbol is written, so it may read the
        current value of the box it is deciding about."""
        state["np_bulk"] = True
        try:
            for sym, cb in np_boxes.items():
                cb.value = bool(keep(sym))
        finally:
            state["np_bulk"] = False
        _np_commit()

    @guard
    def _np_clear():
        _np_bulk_set(lambda sym: False)

    @guard
    def _np_select_all():
        keep = set(net_prem_with_group(_np_current(), np_group_tabs.value))
        _np_bulk_set(lambda sym: sym in keep)

    @guard
    def _np_only_group():
        """Drop everything outside the active group; leave its own ticks alone.

        The group tab filters which checkboxes are VISIBLE, not what is plotted —
        deliberately, so a cross-group selection ($SPX beside XLK) is possible at
        all. The cost of that model is that "just show me this group" would
        otherwise be a two-step (Clear all, then re-tick). This is that step in
        one click, and it is the only place the tab affects the chart."""
        keep = set(net_prem_only_group(_np_current(), np_group_tabs.value))
        _np_bulk_set(lambda sym: sym in keep)

    np_group_tabs.on_value_change(_on_np_group)
    np_mode_sel.on_value_change(_on_np_mode)
    np_all_btn.on_click(_np_select_all)
    np_only_btn.on_click(_np_only_group)
    np_clear_btn.on_click(_np_clear)
    for _cb in np_boxes.values():
        _cb.on_value_change(lambda e: _on_np_symbol())
    _sync_np_controls()

    # Initial paint from the bus cache (graceful-empty if the service is cold).
    # The cheap :ver probes + the small gex_status/sched reads stay inline; the big
    # gamma snapshot (~0.4 MB, 2026-11-15) is read OFF the event loop in _initial_load so the
    # first page build doesn't block the loop for every connected client.
    # Seed the same views the 2 s poll will probe, and no others: a version
    # seeded for a key nobody polls is dead weight, and on a public screen it is
    # a read of the owner's cache that changes nothing on the page.
    if _reads_snap and not _public:
        seen["gamma"] = bus_client.read_version(_snap_view)
    seen["status"] = bus_client.read_version("options:gex_status")
    if not _public:
        seen["netprem"] = bus_client.read_version("options:net_premium")
    else:
        seen["pub_status"] = bus_client.read_version(_pg.STATUS_VIEW)
        pub["status"] = bus_client.read(_pg.STATUS_VIEW)
    if _may_enqueue:
        seen["explain"] = bus_client.read_version("options:gamma_explain")
        seen["analyze"] = bus_client.read_version("options:gamma_analyze")
        seen["briefings"] = bus_client.read_version("options:gamma_briefings")
        seen["history"] = bus_client.read_version("options:gamma_history")
        _sync_sched_btns(bus_client.read_versions(list(_SCHED_VIEWS.values())))
    _paint_status(bus_client.read("options:gex_status"))
    if _may_enqueue:
        # Split from the block above rather than folded into it, so the private
        # page's build order is byte-for-byte what it was.
        _refresh_history_dates(bus_client.read("options:gamma_briefings"))

    @guard_async
    async def _initial_load_public():
        """The public page's first paint: the symbol handed over from the Flow
        Alerts screen (this TAB's, see handoff), if the list offers it, else
        $SPX; then the same switch a pick runs."""
        try:
            await ui.context.client.connected()
        except Exception:  # noqa: BLE001 - no socket: no hand-off, still a page
            pass
        from .handoff import take_pending_gamma
        handed = take_pending_gamma()
        sym = handed if handed in (symbol_in.options or []) else _DEFAULT_SYMBOL
        _set_symbol(sym)
        symbol_in.on_value_change(_on_public_pick)
        await _public_switch(sym)
        # The Net Prem tab's payload, read off the loop now (shared by every tab
        # at one version) so switching to it paints at once, as the private
        # page's _initial_load does. It repaints only if that tab is on screen.
        await _maybe_repaint_netprem(bus_client.read_version("options:net_premium"))

    @guard_async
    async def _initial_load():
        # Big-payload initial read, off-loop. Guarded against the 2 s _poll racing
        # it (both go through state["fetching"]); the poll skips while this runs and
        # this skips if the poll already fetched. Symbol-sync + first paint happen
        # here, and on_value_change is wired AFTER the sync so the programmatic
        # symbol set doesn't enqueue a spurious refresh.
        if _reads_snap and not state.get("fetching"):
            state["fetching"] = True
            try:
                state["snap"] = await run.io_bound(
                    clock.timed("snap", bus_client.read_shared), _snap_view) or None
            finally:
                state["fetching"] = False
        # The Net Prem payload rides the same off-loop initial read (its own key,
        # its own guard) so switching to that view paints immediately.
        if not state.get("np_fetching"):
            state["np_fetching"] = True
            try:
                state["netprem"] = await run.io_bound(
                    clock.timed("netprem", bus_client.read_shared), "options:net_premium")
            finally:
                state["np_fetching"] = False
        # Sync the dropdown to the symbol actually in the cache so a page (re)build
        # doesn't show $SPX while another symbol's data is displayed (which a later
        # refresh would then revert to $SPX). Done BEFORE wiring on_value_change.
        # A symbol handed over from the Flow Alerts tape WINS over the cached one —
        # it is an explicit request — and the refresh below moves the cache to it.
        await _load_history(view_toggle.value)
        # take_pending_gamma is CONSUME-ONCE, so it is called either way: a stash
        # left unread would silently hijack the dropdown on the next page build.
        from .handoff import take_pending_gamma
        handoff_sym = take_pending_gamma()
        # A pinned symbol is the strongest claim there is — the whole page exists
        # to show that one symbol — so it outranks both the handoff and the cache.
        _set_symbol(symbol or handoff_sym or (state["snap"] or {}).get("symbol"))
        # A no-op on the pinned render stand-in — kept as one call rather than a
        # second gate, since selecting a symbol is exactly what cannot happen
        # when there is no dropdown.
        symbol_in.on_value_change(lambda e: _on_symbol_change())
        _render_view()
        await clock.report(ui.run_javascript)
        if handoff_sym:
            _request_refresh()

    _render_view()                       # instant empty/placeholder paint
    ui.timer(0.05, _initial_load_public if _public else _initial_load,
             once=True)                  # big snapshot read off-loop
    if _public:
        ui.timer(_pg.renew_min() * 60.0, _public_renew)   # keep it live while open
        ui.timer(5.0, _public_stamp)                       # the header stamp

    ui.timer(1.0, _tick)                 # countdown display (no fetch)
    ui.timer(2.0, _poll)                 # one coalesced version-poll for all 4 views
    if _may_enqueue:
        ui.timer(120.0, _auto_refresh)   # enqueue a refresh every 120s

    @guard
    def _install_crosshair():
        # Wire the shared bar↔heatmap crosshair once (after the charts mount). The
        # installer latches on the row so repeated calls are no-ops.
        ui.run_javascript(_CROSSHAIR_JS)
    ui.timer(0.4, _install_crosshair, once=True)
    clock.mark("built")
