"""Shared primitives for the Market Regime Console on ``/sentiment``.

Design: docs/design/2026-08-14-market-regime-console/README.md.
Plan + measured spikes: docs/plans/2026-08-14-sentiment-console-redesign-plan.md.

The handoff is 100% inline styles; this app bans them (``test_no_inline_style``),
so every declaration here is a Tailwind class. Its SURFACE half — the card, the
cell, the hairline, the track and the text ladder — is the app's own vocabulary
since 2026-09-19 (the consistency standard,
``docs/plans/2026-09-19-app-ui-consistency-design.md``); only the colours that
encode a READING still come off ``[console]``.
Phase 0/2 spikes measured that the whole vocabulary this needs generates —
glows, the three gradient families, arbitrary opacity, arbitrary grids, and a
full font stack — so nothing here needs a CSS escape hatch. (The page's one
``ui.add_css`` carries the ``pulseDot`` keyframes and nothing else.)

Split deliberately: the geometry and class decisions are PURE functions, unit
tested; the ``mount_*`` helpers are the thin NiceGUI wrappers the cards call, so
the meters cannot drift between the Sentiment and Trend cards.
"""
from pages.fmt import clamp as _clamp  # the ONE copy (pages/fmt.py)
# Every pure decision of the console's read is shared.console_read since
# 2026-11-28, the module the pushed image imports too; only the colours and
# the NiceGUI mounts are this tier's own.
from shared import console_read as _cr
from pages.options import theme
from pages.options.theme import console_glow

_C = theme.CONSOLE_COLORS
_P = theme.THEME["palette"]

# ── the app's surface vocabulary ─────────────────────────────────────────────
# The console's own ground, its neutral text ladder and its one ``line`` colour
# retired with the 2026-09-19 consistency standard: a track, a hairline and a
# text step are SURFACE wherever they live, and the console's were drawn for a
# near-black page this app no longer has. Everything that encodes a READING —
# the band colours, the regime hues, the positive/negative pair — is untouched
# and still comes off ``[console]``.
#
# ``_TRACK_BG`` is the groove a fill moves in; ``_TRACK_EDGE`` is one step
# brighter, for the groove's own rule and for a fixed reference line (the RRG
# crosshair's precedent); ``_ABSENT`` is what every "no reading" wears.
_TRACK_BG = _P["card_border"]
_TRACK_EDGE = _P["btn_border"]
_ABSENT = _P["muted"]

# The three modules that draw the console — this one, ``console_cards`` and
# ``console_regime`` — take their surface classes from HERE rather than each
# reaching into the palette, so a card in one cannot drift from a card in the
# next. They are the app's own tokens, mapped by ROLE exactly as the three
# pages that mount this console mapped them (``desk.py``, ``symbol.py``,
# ``sentiment.py``): a value or a line of body copy is ``TXT``; a label, an
# eyebrow or an absence is ``MUTED``; the quietest furniture is ``DIM``.
CARD = theme.CARD                              # ground · border · 12px · padding
CELL = f"bg-[{_P['card_bg']}]"                 # a readout cell in a hairline grid
HAIRLINE = f"bg-[{_P['card_border']}]"         # a gap-px grid: the GAP is the rule
RULE = f"border-[{_P['card_border']}]"         # a divider
RULE_STRONG = f"border-[{_TRACK_EDGE}]"        # one step brighter
TXT = theme.LABEL
MUTED = theme.MUTED
DIM = f"text-[{_P['icon']}]"

# --- scale ------------------------------------------------------------------
# 0-100 score -> band key: shared.console_read.score_band (thresholds fitted
# to the handoff's five readings; the negative floor is an extrapolation).
_BANDS = _cr.BANDS
score_band = _cr.score_band


def band_hex(key):
    """Band key -> hex, for the fill gradient / marker / value text."""
    return {"positive": _C["positive"], "yellow": _C["yellow"],
            "olive": _C["olive"], "warning": _C["warning"],
            "negative": _C["negative"], "muted": _ABSENT}.get(key, _ABSENT)


_safe = _cr.reading     # finite float, else None: None is NO DATA, never a zero
_hex_rgb = _cr.hex_rgb
_mix = _cr.mix


def marker_hex(value):
    """The end marker is a near-white tint of the series colour. DERIVED rather
    than carrying the handoff's four hand-picked tints, so a new band colour
    cannot arrive without its marker (measured: #35d68a -> #d7f7e8, against the
    handoff's #d9fff0 — imperceptible at a 2px rule)."""
    return _mix(value, "#ffffff", 0.8)


# --- timeframe meter (Sentiment / Trend cards) ------------------------------
RULER_MARKS = (0, 25, 50, 75, 100)
_FILL_ALPHA = 0.22          # the gradient's left stop, per the handoff's 20-25%


def meter_row(label, value):
    """Everything one timeframe row needs, decided here rather than in markup.

    ``value is None`` (a horizon with no usable reading) yields ``no_read``,
    which the console draws as a hatched track + "NO READ" + an em-dash — the
    same honesty rule the rings already follow: never a fabricated neutral.
    """
    v = _safe(value)
    if v is None:
        return {"label": str(label), "value": None, "text": "—",
                "no_read": True, "band": "muted", "hex": _ABSENT,
                "pct": 0.0, "fill": "", "marker": "", "glow": ""}
    v = _clamp(v, 0.0, 100.0)
    band = score_band(v)
    hexv = band_hex(band)
    return {
        "label": str(label), "value": v, "text": f"{v:.0f}", "no_read": False,
        "band": band, "hex": hexv, "pct": v,
        "fill": (f"bg-[linear-gradient(90deg,"
                 f"{theme._alpha_hex(hexv, _FILL_ALPHA)},{hexv})]"),
        "marker": f"bg-[{marker_hex(hexv)}]",
        # Glow only on a STRONG reading — the handoff glows the day meter and
        # leaves week/month flat, so the eye lands on the live number.
        "glow": console_glow(hexv, px=16, alpha=0.45) if band == "positive" else "",
    }


# The "no read" hatch. A diagonal repeating gradient reads as "instrument absent"
# rather than "value is zero", which a flat empty track would not.
NO_READ_HATCH = (f"bg-[repeating-linear-gradient(135deg,"
                 f"{theme._alpha_hex(_ABSENT, 0.10)}_0_6px,transparent_6px_12px)]")


def track_classes():
    """The shared meter track (both timeframe and bipolar rows sit on it)."""
    return (f"relative bg-[{_TRACK_BG}] "
            f"border border-[{_TRACK_EDGE}]")


def width_class(pct):
    """A CONTINUOUS width as a runtime arbitrary value — the documented
    exception to the map-to-a-finite-palette rule (there is no finite set of
    percentages). Rounded to 0.1% so repaints don't churn distinct classes."""
    return f"w-[{_clamp(_safe(pct) or 0.0, 0.0, 100.0):.1f}%]"


def left_class(pct):
    return f"left-[{_clamp(_safe(pct) or 0.0, 0.0, 100.0):.1f}%]"


# --- segmented meter (model confidence) -------------------------------------
SEGMENTS = _cr.SEGMENTS


segmented_cells = _cr.segmented_cells   # half-UP rounding, shared.console_read


# --- bipolar meter (ROC / z-score) ------------------------------------------
# The handoff states BOTH a scale ("right half = 0 -> +5 for ROC and 0 -> +2.5
# for z") and the rendered widths (32% / 10% / 22%). THEY DISAGREE: at scale 5
# the ROC values render 16.3% and 4.8%, not 32% and 10%. All three stated widths
# are self-consistent at scale 2.5, and the README calls the rendering the
# visual source of truth — so 2.5 it is, for both. Verified: 1.63 -> 32.6%,
# 0.48 -> 9.6%, 1.11 -> 22.2%.
BIPOLAR_SCALE = _cr.BIPOLAR_SCALE


def bipolar_geometry(value, scale=BIPOLAR_SCALE):
    """``{side, pct, text, hex}`` for one signed meter.

    ``pct`` is a share of the FULL track (the fill starts at the centre and
    reaches at most 50%), so it can be handed straight to ``width_class``."""
    g = _cr.bipolar(value, scale)
    hexv = {"pos": _C["positive"], "neg": _C["negative"]}.get(g["tone"], _ABSENT)
    return {"side": g["side"], "pct": g["pct"], "text": g["text"], "hex": hexv,
            "value": g["value"]}


# --- chrome -----------------------------------------------------------------
def chip_classes(severity):
    """Diagnostic-tag chip. Two severities only — the finite set Tier 2 now
    publishes on every evidence line (warn = a choppy/crisis scorer produced
    it)."""
    if severity == "warn":
        hexv = _C["negative"]
        return (f"border border-[{hexv}]/[0.34] bg-[{theme._alpha_hex(hexv, 0.12)}] "
                f"text-[{_mix(hexv, '#ffffff', 0.72)}] px-[11px] py-[7px] "
                f"text-[11.5px] tracking-[.08em]")
    hexv = _C["accent"]
    return (f"border border-[{hexv}]/[0.3] bg-[{theme._alpha_hex(hexv, 0.12)}] "
            f"text-[{_mix(hexv, '#ffffff', 0.72)}] px-[11px] py-[7px] "
            f"text-[11.5px] tracking-[.08em]")


def chip_value_class(severity):
    """The numeric half of a chip, which the design colours more strongly than
    its label."""
    return f"text-[{_C['negative'] if severity == 'warn' else _C['accent']}]"


split_tag = _cr.split_tag         # "Balanced profile 0.53" -> ("BALANCED PROFILE", "0.53")
_looks_numeric = _cr.looks_numeric


# --- NiceGUI mounts ---------------------------------------------------------
# Thin on purpose: every decision above is already made. These exist so the two
# score cards cannot let their meters drift apart.
def mount_timeframe_meter(row):
    """One timeframe row: label · track · value."""
    from nicegui import ui

    with ui.row().classes("items-center gap-3 w-full"):
        ui.label(row["label"]).classes(
            f"w-[52px] shrink-0 text-[10px] tracking-[.2em] {MUTED}")
        with ui.element("div").classes(f"flex-1 h-[18px] {track_classes()}"):
            if row["no_read"]:
                ui.element("div").classes(f"absolute inset-0 {NO_READ_HATCH}")
                ui.label("NO READ").classes(
                    "absolute inset-0 flex items-center justify-center "
                    f"text-[9.5px] tracking-[.22em] {DIM}")
            else:
                ui.element("div").classes(
                    f"absolute left-0 top-0 bottom-0 {width_class(row['pct'])} "
                    f"{row['fill']} {row['glow']}")
                ui.element("div").classes(
                    f"absolute w-[2px] -top-[3px] -bottom-[3px] "
                    f"{left_class(row['pct'])} {row['marker']}")
        ui.label(row["text"]).classes(
            f"w-[34px] shrink-0 text-right text-[17px] font-medium "
            f"text-[{row['hex']}]")


def mount_ruler():
    """The 0/25/50/75/100 rule under a meter stack. Spacers match the meter
    row's label/value columns so the ticks line up with the track, not the row."""
    from nicegui import ui

    with ui.row().classes("items-center gap-3 w-full"):
        ui.element("div").classes("w-[52px] shrink-0")
        with ui.row().classes(
                f"flex-1 justify-between border-t {RULE} pt-[5px]"):
            for mark in RULER_MARKS:
                ui.label(str(mark)).classes(f"text-[9.5px] {MUTED}")
        ui.element("div").classes("w-[34px] shrink-0")


def mount_segmented(confidence, hexv=None):
    """The model-confidence meter — N discrete cells."""
    from nicegui import ui

    hexv = hexv or _C["positive"]
    lit_cls = f"flex-1 h-full bg-[{hexv}] {console_glow(hexv, px=12, alpha=0.35)}"
    dim_cls = f"flex-1 h-full bg-[{_TRACK_BG}]"
    with ui.row().classes("gap-[3px] h-[10px] w-full items-stretch"):
        for lit in segmented_cells(confidence):
            ui.element("div").classes(lit_cls if lit else dim_cls)


def mount_bipolar(label, geom):
    """One signed ROC/z row: label · centred track · value."""
    from nicegui import ui

    with ui.row().classes("items-center gap-3 w-full"):
        ui.label(label).classes(
            f"w-[46px] shrink-0 text-[10px] {MUTED}")
        with ui.element("div").classes(f"flex-1 h-[8px] {track_classes()}"):
            # The zero line first, so a fill never paints over the reference.
            ui.element("div").classes(
                f"absolute left-1/2 w-px -top-[3px] -bottom-[3px] "
                f"bg-[{_TRACK_EDGE}]")
            if geom["side"] != "none" and geom["pct"] > 0:
                edge = "left-1/2" if geom["side"] == "right" else "right-1/2"
                ui.element("div").classes(
                    f"absolute {edge} top-0 bottom-0 "
                    f"{width_class(geom['pct'])} bg-[{geom['hex']}] "
                    f"{console_glow(geom['hex'], px=10, alpha=0.4)}")
        ui.label(geom["text"]).classes(
            f"w-[46px] shrink-0 text-right text-[13px] text-[{geom['hex']}]")


def mount_chip(text, severity="info"):
    """A diagnostic tag, with its numeric half lifted out and coloured."""
    from nicegui import ui

    label, value = split_tag(text)
    with ui.row().classes(f"items-center gap-2 {chip_classes(severity)}"):
        ui.label(label)
        if value:
            ui.label(value).classes(f"font-medium {chip_value_class(severity)}")
