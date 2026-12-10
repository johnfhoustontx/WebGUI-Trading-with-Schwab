"""The three top cards of the Market Regime Console — Sentiment, Trend, Signals.

Design: docs/design/2026-08-14-market-regime-console/README.md.

Pure decision helpers first, then ``render_*`` builders that paint into the
current NiceGUI container. The card contents are REBUILT on each repaint rather
than updated element-by-element: the handoff recommends not re-mounting rows,
but this page repaints every 120 s, the console carries no interactive state
(no focus, no expanders; its one tooltip, the trend word's picture, is a plain
hover a repaint may close and the next hover reopens), and the alternative is ~40
element references threaded through ``_apply``. The page already rebuilds its
evidence chips the same way.

This module must NOT import ``pages.sentiment`` — that module imports this one.
Everything it needs arrives as plain data.
"""
from pages import console as K
from pages import desk_gauges as DG
from shared import console_read as _cr  # the console's read, shared with the pushed image
from pages.options import theme
from pages.options.theme import CON_ACCENT

_C = theme.CONSOLE_COLORS

# Card chrome. The console's own gradient card, its condensed display face and
# its neutral text ladder retired with the 2026-09-19 consistency standard —
# these are the APP's card and text steps, taken from ``console`` so the three
# modules that draw this screen cannot drift. ``theme.CARD`` brings its own
# px-4 py-3.5 and 12px radius, which replaces the handoff's 20px padding and
# its square corners: the card is the app's card now, on every screen.
CARD_SHELL = f"{K.CARD} overflow-hidden gap-[18px] w-full h-full"
HEAD_TITLE = f"text-[19px] font-bold tracking-[.16em] {K.TXT}"
HEAD_META = f"text-[10px] tracking-[.18em] {K.DIM}"
# The head note that says a reading is the LAST session's: the console's
# "previous close" colour, so it does not read as boilerplate.
CLOSE_META = f"text-[10px] tracking-[.18em] text-[{_C['warning']}]"
# The Desk's gauges (``desk_gauges`` decides, ``gauge3d`` draws), drawn here
# since 2026-12-10 in place of the hero number and the Day/Week/Month meters.
# ``GAUGE_UID`` prefixes every gradient id the SVG carries, so the three
# gauges on this page cannot collide with each other or with a Desk gauge.
GAUGE_UID = "sg"
GAUGE = "w-full max-w-[400px] self-center"
# The numbers the meters carried, on one line under the gauge.
HORIZONS = f"text-[13px] tracking-[.06em] {K.TXT}"
# The size the Bias word turns into, under that word since the Bias tile went.
SIZE_LABEL = "POSITION SIZE"
EYEBROW = f"text-[10px] tracking-[.22em] {K.DIM}"
LINK = f"text-[11px] tracking-[.22em] {CON_ACCENT}"


# --- pure helpers -----------------------------------------------------------
def hero_parts(value):
    """``(text, hex)`` for a card's hero number. A missing read is an em-dash in
    the muted tint — never a 0, which on a 0-100 score means 'maximally
    bearish' rather than 'no reading'."""
    text, band = _cr.hero_text(value)
    return text, K.band_hex(band)


def pill_classes(hexv):
    return (f"border border-[{hexv}]/[0.45] bg-[{theme._alpha_hex(hexv, 0.16)}] "
            f"px-[10px] py-[4px] text-[12px] tracking-[.16em] text-[{hexv}]")


def tone_hex(tone):
    """Signals tone -> colour.

    DEVIATION from the handoff, deliberate: it hard-codes a hue per CELL (bias
    green, signal teal, yesterday amber), which encodes nothing — on today's
    live data, bias and signal are both *Neutral*, and a fixed green/teal would
    paint a Neutral reading in the colours of Long/Bullish. Colouring by the
    tone the page already computes says something true instead."""
    return {"pos": _C["positive"], "neg": _C["negative"],
            "warn": _C["warning"], "flat": K._ABSENT}.get(tone, K._ABSENT)


def cell_tint(hexv):
    """A cell's background: the app's card ground lifted a tenth toward its
    value colour — derived, so a new tone cannot arrive without its tint."""
    return K._mix(K._P["card_bg"], hexv, 0.10)


DIVERGENCE_BAR_H = _cr.DIVERGENCE_BAR_H   # px at a full 10/10 component score
divergence_bars = _cr.divergence_bars     # [(label, score, height_px, opacity)]
divergence_text = _cr.divergence_text     # "Market Breadth 10 vs Rotation 5"


# --- shared chrome ----------------------------------------------------------
def card_meta(close):
    """A card head's right-hand note: when the reading was taken, off-hours,
    else the scale. The scale is boilerplate; the age is not."""
    return close or "SCALE 0—100"


def _card_head(title, meta, meta_class=None):
    from nicegui import ui
    with ui.row().classes("items-baseline justify-between w-full"):
        ui.label(title).classes(HEAD_TITLE)
        if meta:
            ui.label(meta).classes(meta_class or HEAD_META)


PILL_TIP_PROPS = "max-width=340px"


def pill_tooltip(el, text):
    """Hang a hover sentence on a pill — nothing when there is no sentence.

    Shared with the Desk, whose trend pill is this card's pill in a smaller
    frame, so the two describe one word the same way."""
    from nicegui import ui
    if text:
        with el:
            ui.tooltip(text).props(PILL_TIP_PROPS)


def horizons_text(arcs):
    """"Day 72 · Week 30 · Month 30" — the three readings the meters drew, one
    line under the gauge. A horizon with no usable reading is a dash, never a
    0 (which on this scale is a maximally bearish reading). Pure."""
    parts = []
    for arc in arcs or []:
        if not isinstance(arc, dict):
            continue
        v = _cr.reading(arc.get("value"))
        name = str(arc.get("caption") or "").title()
        parts.append(f"{name} {'—' if v is None else f'{v:.0f}'}")
    return " · ".join(parts)


def _gauge(facts):
    """One Desk gauge for ``desk_gauges``' facts, its hover the Desk's
    sentence (or "No reading yet.")."""
    from nicegui import ui
    pill_tooltip(ui.html(DG.svg(facts, GAUGE_UID)).classes(GAUGE),
                 facts.get("tip"))


def _reading_line(pill, pill_hex, pill_tip, line):
    """The gauge's word as a pill (its hover the word's picture) and, beside it,
    the numbers behind the needle."""
    from nicegui import ui
    with ui.row().classes("items-center justify-center gap-3 w-full"):
        if pill:
            pill_tooltip(ui.label(pill).classes(pill_classes(pill_hex)),
                         pill_tip)
        if line:
            ui.label(line).classes(HORIZONS)


def _link(text):
    from nicegui import ui
    ui.label(text).classes(f"{LINK} border-t {K.RULE} pt-3 w-full")


# --- 4.1 Sentiment ----------------------------------------------------------
def render_sentiment_card(arcs, bias, total, confidence, picture="", close="",
                          size=""):
    """The Desk's Sentiment gauge (needle at Day, W / M on the rim), the Bias
    pill and the three horizons, then position size, model confidence and the
    Components link. ``picture`` is the Bias word's hover sentence; ``close``
    says when a HELD reading was taken ("AS OF MON 14:58 CT"), empty for a
    live one; ``size`` is the band's position size ("0.85x") or a dash."""
    from nicegui import ui
    day = (arcs[0].get("value") if arcs else None)
    _, hero_hex = hero_parts(day)
    conf = K._safe(confidence)
    pill = f"{str(bias or '').upper()} {total}".strip() if bias else ""
    size = str(size or "").strip()
    with ui.column().classes(CARD_SHELL):
        _card_head("MARKET SENTIMENT", card_meta(close),
                   CLOSE_META if close else None)
        _gauge(DG.sentiment_gauge(arcs, pill, picture))
        _reading_line(pill, hero_hex, picture, horizons_text(arcs))
        with ui.column().classes("mt-auto gap-[9px] w-full"):
            if size and size != "—":
                with ui.row().classes("items-baseline justify-between w-full"):
                    ui.label(SIZE_LABEL).classes(EYEBROW)
                    ui.label(size).classes(f"text-[13px] {K.TXT}")
            with ui.row().classes("items-baseline justify-between w-full"):
                ui.label("MODEL CONFIDENCE").classes(EYEBROW)
                ui.label("—" if conf is None else f"{conf * 100:.2f}%").classes(
                    f"text-[13px] text-[{hero_hex}]")
            K.mount_segmented(conf, hero_hex)
            _link("COMPONENTS →")


# --- 4.2 Trend --------------------------------------------------------------
def render_trend_card(arcs, short_state, verdict, guidance, picture="",
                      close=""):
    """The Desk's Trend gauge, the state pill and the three horizons, then the
    verdict block. ``picture`` is the state word's hover sentence; ``close`` is
    ``console_page.close_note`` (regular-hours bars only, so off-hours this is
    the last session's read)."""
    from nicegui import ui
    day = (arcs[0].get("value") if arcs else None)
    _, hero_hex = hero_parts(day)
    word = str(short_state or "").upper()
    with ui.column().classes(CARD_SHELL):
        _card_head("MARKET TREND", card_meta(close),
                   CLOSE_META if close else None)
        _gauge(DG.trend_gauge(arcs, word, picture))
        _reading_line(word, hero_hex, picture, horizons_text(arcs))
        with ui.column().classes("mt-auto gap-[9px] w-full"):
            if verdict or guidance:
                with ui.column().classes(
                        f"gap-[6px] w-full border-l-[3px] border-[{hero_hex}] "
                        f"bg-[linear-gradient(90deg,"
                        f"{theme._alpha_hex(hero_hex, 0.14)},transparent)] "
                        f"px-[14px] py-[12px]"):
                    if verdict:
                        ui.label(str(verdict).upper()).classes(
                            f"text-[19px] font-bold "
                            f"tracking-[.1em] text-[{hero_hex}]")
                    if guidance:
                        # Body copy you are meant to READ, so the app's bright
                        # step — ``symbol.py``'s ``_LINE`` precedent.
                        ui.label(guidance).classes(
                            f"text-[12px] leading-[1.55] {K.TXT}")
            _link("TREND DETAIL →")


# --- 4.3 Signals ------------------------------------------------------------
def signals_meta(reads, close=""):
    """The Signals card's head note: how many tiles have a reading, and whether
    they are live or the held closing ones. It read "LIVE" all night."""
    return f"{reads} READS · {close or 'LIVE'}"


def render_signals_card(rows, velocity_values, divergence_detail, close="",
                        derived=None, momentum_picture=""):
    """The Desk's Momentum gauge with its word and three-session change, then
    the Yesterday / Change readouts, the three signed ROC/z meters and the
    divergence alert.

    ``rows`` are ``sentiment.signal_tile_rows``. Its BIAS row is not drawn
    here: Bias is where the score sits, which is the Sentiment gauge's needle
    and pill, so a Bias dial (or tile) beside it always said the same thing -
    dropped by request on 2026-12-10, as the Desk dropped it on 2026-11-30.
    ``derived`` is the composite view's (``momentum``, ``momentum_pos``,
    ``velocity``) and ``momentum_picture`` the Momentum word's hover.
    """
    from nicegui import ui
    rows = [r for r in (rows or []) if isinstance(r, dict)]
    mom = next((r for r in rows if r.get("key") == "momentum"), {})
    cells = [r for r in rows if r.get("key") not in ("bias", "momentum")]
    shown = ([mom] if mom else []) + cells
    reads = sum(1 for r in shown if str(r.get("value", "—")) != "—")
    word = str(mom.get("value") or "—").strip()
    with ui.column().classes(f"{CARD_SHELL} gap-4"):
        _card_head("SIGNALS", signals_meta(reads, close),
                   CLOSE_META if close
                   else f"text-[10px] tracking-[.18em] {CON_ACCENT}")
        _gauge(DG.momentum_gauge(derived, momentum_picture))
        if word != "—":
            _reading_line(word.upper(), tone_hex(mom.get("tone")),
                          mom.get("tip"), str(mom.get("descriptor") or ""))
        # The 1px gap IS the hairline grid — the handoff's own technique.
        with ui.element("div").classes(
                f"grid grid-cols-2 gap-px w-full {K.HAIRLINE} "
                f"border {K.RULE}"):
            for r in cells:
                hexv = tone_hex(r.get("tone"))
                with ui.column().classes(
                        f"gap-[6px] px-4 pt-4 pb-[14px] "
                        f"bg-[{cell_tint(hexv)}]"
                        + (" col-span-2" if r.get("wide") else "")):
                    ui.label(str(r.get("label", ""))).classes(
                        f"text-[10px] tracking-[.24em] {K.DIM}")
                    pill_tooltip(ui.label(str(r.get("value", "—"))).classes(
                        f"text-[32px] font-bold "
                        f"tracking-[.06em] text-[{hexv}]"), r.get("tip"))
                    ui.label(str(r.get("descriptor", ""))).classes(
                        f"text-[10px] tracking-[.16em] {K.MUTED}")
        vals = velocity_values if isinstance(velocity_values, dict) else {}
        with ui.column().classes("gap-3 w-full"):
            ui.label("RATE OF CHANGE · Z-SCORE").classes(
                f"text-[10px] tracking-[.24em] {K.DIM}")
            for label, key in (("3D ROC", "roc_3d"), ("5D ROC", "roc_5d"),
                               ("20D Z", "z_20d")):
                K.mount_bipolar(label, K.bipolar_geometry(vals.get(key)))
        bars = divergence_bars(divergence_detail)
        if bars:
            neg = _C["negative"]
            with ui.row().classes(
                    f"mt-auto items-center gap-4 w-full px-[14px] py-[12px] "
                    f"border border-[{neg}]/[0.3] "
                    f"bg-[{theme._alpha_hex(neg, 0.10)}]"):
                with ui.column().classes("gap-1 flex-1"):
                    ui.label("DIVERGENCE · LOW CONVICTION").classes(
                        f"text-[10px] tracking-[.24em] text-[{neg}]")
                    ui.label(divergence_text(divergence_detail)).classes(
                        f"text-[12px] text-[{K._mix(neg, '#ffffff', 0.6)}]")
                with ui.row().classes("items-end gap-1 h-[30px]"):
                    for _name, _score, h, opacity in bars:
                        ui.element("div").classes(
                            f"w-[9px] h-[{h}px] bg-[{neg}] "
                            f"opacity-[{opacity}]")
