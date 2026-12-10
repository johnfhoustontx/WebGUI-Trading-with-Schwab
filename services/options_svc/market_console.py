"""The Market Regime Console, rendered as static HTML for the pushed snapshot.

This is a MIRROR of the Tier-1 console that ``/sentiment`` renders — the same
information design, the same hierarchy, the same numbers in the same places —
built as plain HTML/SVG strings so ``briefing_image.render_html_png`` can turn it
into the 30-minute phone image.

WHY MIRROR RATHER THAN IMPORT (the recurring question, answered once)
--------------------------------------------------------------------
``webgui/pages/console*.py`` is Tier 1. It imports ``nicegui`` and paints into a
live container; this module is Tier 2 and returns strings. There is no version of
"just import the page" that works. So the two are kept in step by CONTRACT, and
the contract is this file: every constant and every pure decision below names the
Tier-1 function it mirrors, so a future change on either side has a stated
counterpart to look for. That pattern already existed for the old ring geometry
(``RING_START_DEG``/``RING_RADII`` in ``market_snapshot``, deleted here along
with the rings themselves); this widens it from three numbers to the whole
console, because the whole console is what drifted.

SINCE 2026-12-10 MOST OF IT IS NO LONGER A MIRROR. ``/sentiment`` took the
Desk's gauges and Regime tile, and so did this image, by request. The gauges
are ``shared.desk_gauges`` / ``shared.gauge3d`` and the slabs' colours, icons
and shapes ``shared.regime_slabs``: the SAME code the page draws from, so they
cannot drift. Every decision is ``shared.console_read``'s. What is still this
renderer's own is the HTML and CSS around them and the palette.

What each Tier-1 module still contributes as a stated counterpart:

  ``pages/console.py``        segmented + bipolar meters
  ``pages/console_cards.py``  the three cards' order, pills, tone colours
  ``pages/regime_strip.py``   the slab tile's layout (its values are shared)
  ``pages/console_page.py``   header chips, assembly order, footer summary
  ``config/theme.toml`` ``[console]``   the palette (``PALETTE`` below)

WHAT DELIBERATELY DID NOT COME ACROSS
-------------------------------------
The push is a glanceable image, not a page, so anything whose meaning is an
INTERACTION is dropped rather than faked:

  * the "COMPONENTS →" and "TREND DETAIL →" links (they open press-and-hold
    popups that a PNG has no way to offer);
  * the gauges' and the slabs' hover sentences, and the slabs' sweep (a still
    frame shows where it settles);
  * the expander under the slabs (the regime share table, the lead and the
    diagnostic tags): by request, the image prints the page's address there
    instead, and the caption carries it as a link;
  * the header dot's ``con-pulse`` animation (a still frame of a pulse is just a
    dot, so it is drawn as a static dot with the same glow);
  * the busy/refresh overlay and the waiting states tied to a live cache poll.

The ONE thing here that the console does NOT have is :func:`transition_line` —
see its docstring for why a still image earns it and a live page does not.

Pure: every function takes plain dicts/lists and returns a string. The one
exception is ``session_chip``, which asks ``shared.market_calendar`` what session
it is — the same single source of truth Tier 1 asks, guarded so it can never
raise, and injectable for tests.
"""
import html as _html

# Every pure DECISION (bands, tones, meters, the regime ranking, the share-change
# and footer text) is shared.console_read since 2026-11-28, the same module the
# page imports, so the image and the page can no longer drift. Only the palette
# and the HTML below are this renderer's own.
from shared import console_read as _cr
from shared import desk_gauges as _DG
from shared import regime_slabs as _SL
from shared import site_nav  # the one disclaimer (audit UI-17/22)

# ── palette ─────────────────────────────────────────────────────────────────
# MIRRORS config/theme.toml [console]. Hard-coded rather than read, because this
# module is Tier 2 and ``market_snapshot`` is documented as reading nothing —
# and because a push that silently restyled itself when someone edited the
# webgui's theme file would be worse than one that stays put until edited here.
PALETTE = {
    "page_bg": "#05070b",
    "wash": "#0b1620",
    "card_from": "#0e161e",
    "card_to": "#070a0f",
    "cell_bg": "#0a0e14",
    "line": "#788ca0",
    "accent": "#22e3d3",
    "text_primary": "#e7edf3",
    "text_secondary": "#a9bac7",
    "text_muted": "#8fa1b0",
    "text_label": "#6b7d8d",
    "text_dim": "#5d6f7e",
    "text_faint": "#4b5a67",
    "positive": "#35d68a",
    "negative": "#f2646b",
    "warning": "#e0b74e",
    "olive": "#b9cf6a",
    "yellow": "#d7d76a",
    "regime_mean_reversion": "#6f86ff",
    "regime_trending": "#35d68a",
    "regime_breakout": "#f0b83c",
    "regime_breakout_zero": "#6a5c33",
    "regime_choppy": "#c3ccd6",
    "regime_crisis": "#f2646b",
    # The Trending slab's down and mixed tones: MIRRORS config/theme.toml
    # [semantic] negative and neutral (the page's theme.NEG_RGB / NEUTRAL_HEX),
    # pinned by tests/test_market_console.py.
    "trend_down": "#f08183",
    "trend_mixed": "#9ba4c4",
}
_P = PALETTE

# MIRRORS theme.CONSOLE_ALPHA.
ALPHA = {"hairline": 0.18, "border": 0.2, "track": 0.09, "track_border": 0.14,
         "rule": 0.18, "card": 0.95}

# The console's display face. Tier 1 loads Rajdhani from Google Fonts; this
# renderer must NOT, because a scheduled push runs inside a subprocess timeout
# and a render-blocking <link> to fonts.googleapis.com turns one DNS hiccup into
# a snapshot that degrades to a TEXT caption. Measured (headless, this machine,
# "TRENDING" at 40px/4px tracking): remote Rajdhani 186 css px, local Bahnschrift
# 214, Segoe UI 231 — so Bahnschrift keeps most of the condensed feel with no
# network at all. A locally-installed Rajdhani still wins if present.
#
# SINGLE quotes are load-bearing: this string is also interpolated into an SVG
# `font-family="…"` ATTRIBUTE, and a double quote inside would terminate it
# early — which it did, silently, until the first render showed the dial's
# regime name in the default face.
DISPLAY_FONT = ("Rajdhani,Bahnschrift,'Segoe UI Semibold','Segoe UI',"
                "system-ui,sans-serif")


def _alpha_hex(value, alpha):
    """'#788ca0' + 0.2 -> '#788ca033'. MIRRORS theme._alpha_hex."""
    a = max(0, min(255, int(round(float(alpha) * 255))))
    return f"{value}{a:02x}"


_hex_rgb = _cr.hex_rgb
_mix = _cr.mix


def _glow(value, px=16, alpha=0.45):
    """MIRRORS theme.console_glow, as a CSS declaration rather than a class."""
    r, g, b = _hex_rgb(value)
    return f"box-shadow:0 0 {px}px rgba({r},{g},{b},{alpha})"


_safe = _cr.reading


def _e(v):
    return _html.escape(str(v if v is not None else ""))


# ── score bands (shared.console_read; the hex is this renderer's) ───────────
score_band = _cr.score_band


def band_hex(key):
    return {"positive": _P["positive"], "yellow": _P["yellow"],
            "olive": _P["olive"], "warning": _P["warning"],
            "negative": _P["negative"], "muted": _P["text_dim"]}.get(
                key, _P["text_dim"])


# ── hero colour (shared.console_read.hero_text) ─────────────────────────────
def hero_parts(value):
    """``(text, hex)`` for a 0-100 reading: the band colour the pill and the
    confidence wear. MIRRORS console_cards.hero_parts."""
    text, band = _cr.hero_text(value)
    return text, band_hex(band)


# ── the Desk's gauges (shared.desk_gauges, the page's own code) ─────────────
# Since 2026-12-10 the cards draw the SAME gauge SVG ``/sentiment`` draws:
# ``shared.desk_gauges`` decides the needle and ``shared.gauge3d`` draws it,
# for both tiers. Only the id prefix is this renderer's.
GAUGE_UID = "ms"
horizons_line = _DG.horizons_line


def _gauge_html(facts):
    return f'<div class="cn-gauge">{_DG.svg(facts, GAUGE_UID)}</div>'


def _pill_html(text, hexv):
    return (f'<span class="cn-pill" style="border-color:{_alpha_hex(hexv, 0.45)};'
            f'background:{_alpha_hex(hexv, 0.16)};color:{hexv}">'
            f'{_e(text)}</span>')


def _reading_html(pill, hexv, line):
    """The gauge's word as a pill and, beside it, the numbers behind the
    needle. MIRRORS console_cards._reading_line."""
    if not pill and not line:
        return ""
    return ('<div class="cn-reading">'
            + (_pill_html(pill, hexv) if pill else "")
            + (f'<span class="cn-horizons">{_e(line)}</span>' if line else "")
            + '</div>')


# ── segmented confidence meter (shared.console_read) ────────────────────────
SEGMENTS = _cr.SEGMENTS
segmented_cells = _cr.segmented_cells


def _segmented_html(confidence, hexv):
    cells = []
    for lit in segmented_cells(confidence):
        if lit:
            cells.append(f'<i style="background:{hexv};'
                         f'{_glow(hexv, px=12, alpha=0.35)}"></i>')
        else:
            cells.append(f'<i style="background:'
                         f'{_alpha_hex(_P["line"], ALPHA["hairline"])}"></i>')
    return f'<div class="cn-seg">{"".join(cells)}</div>'


# ── bipolar ROC / z meter (shared.console_read.bipolar) ─────────────────────
BIPOLAR_SCALE = _cr.BIPOLAR_SCALE


def bipolar_geometry(value, scale=BIPOLAR_SCALE):
    g = _cr.bipolar(value, scale)
    hexv = {"pos": _P["positive"], "neg": _P["negative"]}.get(g["tone"], _P["text_dim"])
    return {"side": g["side"], "pct": g["pct"], "text": g["text"], "hex": hexv,
            "value": g["value"]}


def _bipolar_html(label, geom):
    fill = ""
    if geom["side"] != "none" and geom["pct"] > 0:
        edge = "left:50%" if geom["side"] == "right" else "right:50%"
        fill = (f'<i class="cn-bi-fill" style="{edge};width:{geom["pct"]:.1f}%;'
                f'background:{geom["hex"]};'
                f'{_glow(geom["hex"], px=10, alpha=0.4)}"></i>')
    return (f'<div class="cn-bi">'
            f'<span class="cn-bi-l">{_e(label)}</span>'
            f'<span class="cn-bi-track"><i class="cn-bi-zero"></i>{fill}</span>'
            f'<span class="cn-bi-v" style="color:{geom["hex"]}">'
            f'{_e(geom["text"])}</span></div>')


# ── Signals tones (MIRRORS console_cards.tone_hex / cell_tint) ──────────────
def tone_hex(tone):
    return {"pos": _P["positive"], "neg": _P["negative"],
            "warn": _P["warning"], "flat": _P["text_muted"]}.get(
                tone, _P["text_muted"])


def cell_tint(hexv):
    return _mix("#080c11", hexv, 0.10)


# The four Signals cells. MIRRORS sentiment.SIGNAL_TILE_DEFS (label +
# descriptor); the page's Material icons are dropped — the push has no icon font.
SIGNAL_DEFS = (
    ("bias", "BIAS", "MARKET DIRECTION"),
    ("momentum", "MOMENTUM", "3-SESSION CHANGE"),
    ("yesterday", "YESTERDAY", "PREVIOUS CLOSE"),
    ("change", "CHANGE", "VS YESTERDAY"),
)

# The tones (shared.console_read): the page's are the same functions.
_WORD_TONE = _cr.WORD_TONE
word_tone = _cr.word_tone
band_tone = _cr.band_tone
change_tone = _cr.change_tone


def signal_rows(bias, momentum, total, prev_total):
    """The 2x2 readout, MIRRORING ``sentiment.tiles`` + ``signal_tile_rows``.

    ``total``/``prev_total`` are the 0-10 composite for today and the prior
    scored session; YESTERDAY and CHANGE read an em-dash (tone ``flat``) when
    there is no prior session rather than inventing a band for it."""
    t, p = _safe(total), _safe(prev_total)
    if p is None:
        yest, chg = "—", "—"
    else:
        yest = f"{p:.2f}"
        chg = "—" if t is None else f"{t - p:+.2f}"
    values = {"bias": str(bias or "—"), "momentum": str(momentum or "—"),
              "yesterday": yest, "change": chg}
    tones = {"bias": word_tone(bias), "momentum": _cr.momentum_tone(momentum),
             "yesterday": "flat" if p is None else band_tone(p),
             "change": change_tone(chg)}
    return [{"key": k, "label": lab, "descriptor": desc,
             "value": values[k], "tone": tones[k]}
            for k, lab, desc in SIGNAL_DEFS]


# ── divergence (shared.console_read) ────────────────────────────────────────
DIVERGENCE_BAR_H = _cr.DIVERGENCE_BAR_H
divergence_bars = _cr.divergence_bars
divergence_text = _cr.divergence_text


# ── regime ranking (shared.console_read) ────────────────────────────────────
REGIME_ORDER = _cr.REGIME_ORDER
REGIME_LABELS = _cr.REGIME_LABELS
REGIME_NOTES = _cr.REGIME_NOTES
ZERO_NOTE = _cr.ZERO_NOTE
SESSION_GAP_SEC = _cr.SESSION_GAP_SEC
_EMERGING_FLOOR = _cr.EMERGING_FLOOR

# Direction words. MIRRORS scoring/market_regime — the pushed image must never
# print a raw contract key, which is the bug the rename exists to prevent.
_REGIME_DIRECTIONAL = {
    "trending": {(1, True): "Rallying", (1, False): "Firming",
                 (-1, True): "Retreating", (-1, False): "Softening"},
    "breakout": {(-1, True): "Breakdown", (-1, False): "Breakdown"},
}


def regime_label(key, direction=0, strong=False):
    key = str(key)
    base = REGIME_LABELS.get(key, key)
    words = _REGIME_DIRECTIONAL.get(key)
    if not words or direction not in (-1, 1) or isinstance(direction, bool):
        return base
    return words.get((direction, bool(strong)), base)


# ── header chips + footer (MIRRORS console_page) ────────────────────────────
STALE_AFTER_SEC = 420


def as_of_parts(composite_at, now=None):
    """``(text, stale)`` for the DATA AS OF chip. MIRRORS console_page.

    Worth surfacing in a push for the same reason it is on the page: every
    number here comes from one cache, and a stalled publisher would otherwise
    render a confident image of an old snapshot with nothing saying so."""
    import datetime as _dt
    from zoneinfo import ZoneInfo
    now = now or _dt.datetime.now(_dt.timezone.utc)
    stamp = _parse_iso(composite_at)
    if stamp is None:
        return "NO DATA", True
    age = (now - stamp).total_seconds()
    local = stamp.astimezone(ZoneInfo("America/Chicago"))
    return (f"{local:%H:%M} CT · {'STALE' if age > STALE_AFTER_SEC else 'LIVE'}",
            age > STALE_AFTER_SEC)


def _parse_iso(value):
    import datetime as _dt
    if not value:
        return None
    try:
        d = _dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return d if d.tzinfo else d.replace(tzinfo=_dt.timezone.utc)


def session_chip(now=None):
    """"US EQUITIES · RTH" / "· EXT" / "· CLOSED". MIRRORS
    console_page.session_label, over the SAME ``shared.market_calendar``.

    The one impure call in this module. Guarded: a chip must never break the
    push, and ``now`` is injectable so tests stay deterministic."""
    try:
        import datetime as _dt
        from zoneinfo import ZoneInfo

        from shared import market_calendar as cal
        now = now or _dt.datetime.now(ZoneInfo("America/Chicago"))
        if not cal.is_trading_day(now.date()):
            return "US EQUITIES · CLOSED"
        if cal.is_regular_hours(now):
            return "US EQUITIES · RTH"
        if cal.is_extended_hours(now):
            return "US EQUITIES · EXT"
    except Exception:  # noqa: BLE001
        return "US EQUITIES"
    return "US EQUITIES · CLOSED"


# Two decimals since 2026-11-28, as the page prints it (the image printed one).
footer_summary = _cr.footer_summary


def _chip_box(label, value, hexv, accent=True):
    lab_col = hexv if accent else _P["text_dim"]
    val_col = hexv if accent else _P["text_primary"]
    return (f'<div class="cn-chipbox" style="border-color:{_alpha_hex(hexv, 0.35)};'
            f'background:{_alpha_hex(hexv, 0.08)}">'
            f'<span class="cn-chipbox-l" style="color:{lab_col}">{_e(label)}</span>'
            f'<span class="cn-chipbox-v" style="color:{val_col}">{_e(value)}</span>'
            f'</div>')


# ── cards ───────────────────────────────────────────────────────────────────
def _card_head(title, meta, meta_color=None):
    meta_html = ""
    if meta:
        col = f";color:{meta_color}" if meta_color else ""
        meta_html = f'<span class="cn-card-meta" style="{col.lstrip(";")}">{_e(meta)}</span>'
    return (f'<div class="cn-card-h"><span class="cn-card-t">{_e(title)}</span>'
            f'{meta_html}</div>')


def _size_row(size):
    size = str(size or "").strip()
    if not size or size == "—":
        return ""
    return ('<div class="cn-foot-h"><span>POSITION SIZE</span>'
            f'<span style="color:{_P["text_primary"]}">{_e(size)}</span></div>')


def sentiment_card_html(arcs, bias, total, confidence, size=""):
    """MIRRORS console_cards.render_sentiment_card: the Desk's Sentiment gauge
    (needle at Day, W / M on the rim), the Bias pill and the three horizons,
    then position size and model confidence.

    The 0-10 composite appears ONLY inside the bias pill ("NEUTRAL 5.04"); the
    gauge and the horizons are 0-100, as on the page."""
    arcs = list(arcs or [])
    day = arcs[0].get("value") if arcs and isinstance(arcs[0], dict) else None
    _t, hero_hex = hero_parts(day)
    conf = _safe(confidence)
    pill = f"{str(bias or '').upper()} {total}".strip() if bias else ""
    return (
        '<div class="cn-card">'
        + _card_head("MARKET SENTIMENT", "SCALE 0—100")
        + _gauge_html(_DG.sentiment_gauge(arcs, pill))
        + _reading_html(pill, hero_hex, horizons_line(arcs))
        + '<div class="cn-foot">'
        + _size_row(size)
        + '<div class="cn-foot-h"><span>MODEL CONFIDENCE</span>'
          f'<span style="color:{hero_hex}">'
          f'{"—" if conf is None else f"{conf * 100:.2f}%"}</span></div>'
        + _segmented_html(conf, hero_hex)
        + '</div></div>')


def trend_card_html(arcs, short_state, verdict, guidance):
    """MIRRORS console_cards.render_trend_card: the Desk's Trend gauge, the
    state pill and the three horizons, then the verdict block."""
    arcs = list(arcs or [])
    day = arcs[0].get("value") if arcs and isinstance(arcs[0], dict) else None
    _t, hero_hex = hero_parts(day)
    word = str(short_state or "").upper()
    block = ""
    if verdict or guidance:
        inner = ""
        if verdict:
            inner += (f'<span class="cn-verdict" style="color:{hero_hex}">'
                      f'{_e(str(verdict).upper())}</span>')
        if guidance:
            inner += f'<span class="cn-guidance">{_e(guidance)}</span>'
        block = (f'<div class="cn-verdict-box" style="border-left-color:{hero_hex};'
                 f'background:linear-gradient(90deg,'
                 f'{_alpha_hex(hero_hex, 0.14)},transparent)">{inner}</div>')
    return (
        '<div class="cn-card">'
        + _card_head("MARKET TREND", "SCALE 0—100")
        + _gauge_html(_DG.trend_gauge(arcs, word))
        + _reading_html(word, hero_hex, horizons_line(arcs))
        + f'<div class="cn-foot">{block}</div></div>')


def momentum_change(velocity_values):
    """"3-SESSION CHANGE +1.23" under the Momentum gauge, or "" with none."""
    vals = velocity_values if isinstance(velocity_values, dict) else {}
    roc = _cr.reading(vals.get("roc_3d"))
    return "" if roc is None else f"3-SESSION CHANGE {roc:+.2f}"


def signals_card_html(rows, velocity_values, divergence_detail, derived=None):
    """MIRRORS console_cards.render_signals_card: the Desk's Momentum gauge with
    its word and three-session change, then Yesterday / Change, the three
    signed ROC/z meters and the divergence alert.

    ``rows`` are :func:`signal_rows`. Its BIAS row is not drawn: Bias is the
    Sentiment gauge's own word and pill, as on the page (2026-12-10).
    ``derived`` is the composite view's (``momentum``, ``momentum_pos``,
    ``velocity``). A still frame drops the page's "· LIVE" (the DATA AS OF chip
    in the header is where freshness belongs in an image)."""
    rows = [r for r in (rows or []) if isinstance(r, dict)]
    mom = next((r for r in rows if r.get("key") == "momentum"), {})
    shown_cells = [r for r in rows if r.get("key") not in ("bias", "momentum")]
    reads = sum(1 for r in ([mom] if mom else []) + shown_cells
                if str(r.get("value", "—")) != "—")
    word = str(mom.get("value") or "—").strip()
    d = derived if isinstance(derived, dict) else {}
    if not d.get("velocity") and isinstance(velocity_values, dict):
        d = dict(d, velocity={"values": velocity_values})
    reading = (_reading_html(word.upper(), tone_hex(mom.get("tone")),
                             momentum_change(velocity_values))
               if word != "—" else "")
    cells = []
    for r in shown_cells:
        hexv = tone_hex(r.get("tone"))
        cells.append(
            f'<div class="cn-sig" style="background:{cell_tint(hexv)}">'
            f'<span class="cn-sig-l">{_e(r.get("label", ""))}</span>'
            f'<span class="cn-sig-v" style="color:{hexv}">'
            f'{_e(r.get("value", "—"))}</span>'
            f'<span class="cn-sig-d">{_e(r.get("descriptor", ""))}</span></div>')
    vals = velocity_values if isinstance(velocity_values, dict) else {}
    meters = "".join(
        _bipolar_html(label, bipolar_geometry(vals.get(key)))
        for label, key in (("3D ROC", "roc_3d"), ("5D ROC", "roc_5d"),
                           ("20D Z", "z_20d")))
    bars = divergence_bars(divergence_detail)
    alert = ""
    if bars:
        neg = _P["negative"]
        bar_html = "".join(
            f'<i style="height:{h}px;background:{neg};opacity:{op}"></i>'
            for _n, _s, h, op in bars)
        alert = (f'<div class="cn-diverge" style="border-color:{_alpha_hex(neg, 0.3)};'
                 f'background:{_alpha_hex(neg, 0.10)}">'
                 f'<span class="cn-diverge-t">'
                 f'<span class="cn-diverge-h" style="color:{neg}">'
                 f'DIVERGENCE · LOW CONVICTION</span>'
                 f'<span class="cn-diverge-b" '
                 f'style="color:{_mix(neg, "#ffffff", 0.6)}">'
                 f'{_e(divergence_text(divergence_detail))}</span></span>'
                 f'<span class="cn-diverge-bars">{bar_html}</span></div>')
    return (
        '<div class="cn-card cn-card-sig">'
        + _card_head("SIGNALS", f"{reads} READS", _P["accent"])
        + _gauge_html(_DG.momentum_gauge(d))
        + reading
        + f'<div class="cn-siggrid">{"".join(cells)}</div>'
        + '<div class="cn-roc"><span class="cn-roc-h">'
          'RATE OF CHANGE · Z-SCORE</span>'
        + meters + '</div>'
        + f'<div class="cn-foot">{alert}</div></div>')


# ── regime block ────────────────────────────────────────────────────────────
def transition_line(regime):
    """"Balanced → Rallying · 60%", or "" when no flip is in progress.

    An ADDITION to the mirrored design, and the one place this file deliberately
    carries something the console does not: ``/sentiment`` dropped the transition
    line, but it can be re-read at any moment, while a 30-minute image is a
    single glance — "the regime is mid-flip" is worth its one line there.

    It renders DISPLAY words, never the raw contract keys. A
    "mean_reversion → trending" reaching a phone is exactly the bug the regime
    rename exists to prevent, and it is what this line used to say."""
    r = regime if isinstance(regime, dict) else {}
    tr = r.get("transition")
    if not isinstance(tr, dict) or not tr.get("to"):
        return ""
    d = r.get("direction")
    d = d if d in (-1, 1) and not isinstance(d, bool) else 0
    strong = r.get("direction_strong") is True
    prog = _safe(tr.get("progress"))
    tail = f" · {prog * 100:.0f}%" if prog is not None else ""
    return (f'{regime_label(tr.get("from", ""), d, strong)} → '
            f'{regime_label(tr.get("to", ""), d, strong)}{tail}')


# ── the Regime tile (shared.regime_slabs; MIRRORS pages/regime_strip.py) ───
# The five slabs, drawn still: the committed regime lit, raised and glowing,
# the other four dim. The colours, icons and shapes are shared.regime_slabs,
# which the page builds its classes from. The page's sweep is an animation and
# a still frame shows where it settles. The Trending slab's down and mixed
# tones take this renderer's loss red and neutral (PALETTE ``trend_down`` /
# ``trend_mixed``), each the theme's [semantic] colour.
def _rgba(c):
    return f"rgba({c[0]},{c[1]},{c[2]},{c[3]:g})"


def slab_style(key, tone=_SL.UP):
    """``(face, glow, floor, icon)`` for a LIT slab: three face colours, the
    glow and floor ``(r, g, b, a)``, the icon name. Only Trending has a tone."""
    if key == "trending" and tone in (_SL.DOWN, _SL.MIXED):
        c = _hex_rgb(_P["trend_down" if tone == _SL.DOWN else "trend_mixed"])
        face = tuple("#%02x%02x%02x" % rgb for rgb in _SL.tone_face(c))
        return face, (*c, 0.95), (*c, 0.55), _SL.TONE_ICONS[tone]
    return _SL.LIT[key], _SL.GLOW[key], _SL.FLOOR[key], _SL.ICONS[key]


def _icon_font_url():
    """The Material Icons font the page's slabs use, as a ``file:`` URL, read
    from the installed NiceGUI package's own ``fonts.css`` (its file names are
    hashed, so they are looked up, never written down). "" when it cannot be
    found: the slabs are then drawn without their pictures, never with the
    icon's NAME printed in their place. No import of NiceGUI: ``find_spec``
    only locates the package."""
    global _ICON_FONT
    if _ICON_FONT is not None:
        return _ICON_FONT
    _ICON_FONT = ""
    try:
        import importlib.util
        import pathlib
        import re
        spec = importlib.util.find_spec("nicegui")
        if spec and spec.origin:
            static = pathlib.Path(spec.origin).parent / "static"
            css = (static / "fonts.css").read_text(encoding="utf-8")
            m = re.search(r'font-family:\s*"Material Icons";[^}]*?'
                          r'src:\s*url\(([^)]+\.woff2)\)', css)
            if m:
                font = (static / m.group(1).strip("'\"")).resolve()
                if font.is_file():
                    _ICON_FONT = font.as_uri()
    except Exception:  # noqa: BLE001 -- the slabs draw without pictures
        _ICON_FONT = ""
    return _ICON_FONT


_ICON_FONT = None


def _slab_html(key, lit, tone, icons):
    face, glow, floor, icon = slab_style(key, tone)
    if not lit:
        face, icon = _SL.DIM[key], _SL.ICONS[key]
    grad = f"linear-gradient(180deg,{face[0]},{face[1]},{face[2]})"
    chamfer = _SL.CHAMFER.get(key)
    shape = (f"clip-path:polygon({chamfer})" if chamfer
             else "border-radius:3px")
    if lit:
        slab_style_attr = (f"filter:drop-shadow(0 0 {_SL.GLOW_PX}px "
                           f"{_rgba(glow)});transform:scale(1.08) "
                           f"translateY(-3px);z-index:2")
        words = "color:#ffffff;text-shadow:0 1px 3px rgba(0,0,0,0.75)"
        floor_html = (f'<i class="cn-slab-floor" style="background:'
                      f'linear-gradient(180deg,{_rgba(floor)},transparent)"></i>')
    else:
        slab_style_attr = "filter:drop-shadow(0 6px 6px rgba(0,0,0,0.7))"
        words = (f"color:{_SL.TEXT_DIM[key]};"
                 f"opacity:{_SL.TEXT_DIM_OPACITY:g}")
        floor_html = ""
    pic = (f'<span class="cn-slab-ico">{_e(icon)}</span>' if icons else "")
    return (f'<div class="cn-slab{" cn-slab-lit" if lit else ""}" '
            f'style="{slab_style_attr}">'
            f'<div class="cn-slab-b" style="{shape}">'
            f'<i class="cn-slab-face" style="background:{grad}"></i>'
            '<i class="cn-slab-sheen"></i><i class="cn-slab-bevel"></i>'
            '<i class="cn-slab-edge"></i><i class="cn-slab-lip"></i>'
            '<i class="cn-slab-sides"></i></div>'
            + floor_html
            + f'<div class="cn-slab-w" style="{words}">{pic}'
            f'<span class="cn-slab-n">{_e(REGIME_LABELS.get(key, key))}</span>'
            f'<span class="cn-slab-g">{_e(REGIME_NOTES.get(key, ""))}</span>'
            '</div></div>')


def regime_tile_html(regime, link=""):
    """The Regime tile: the five slabs with the COMMITTED regime lit (none with
    no commit), then the transition line when a flip is in progress and the
    link to the page, where the regime share, lead and diagnostic tags are.

    Those three are not drawn here (by request, 2026-12-10): the page keeps
    them under the slabs, and the caption carries the link."""
    r = regime if isinstance(regime, dict) else {}
    lit = _SL.lit_key(r.get("committed_label"))
    tone = _SL.tone(_cr.regime_name(r))
    icons = bool(_icon_font_url())
    slabs = "".join(_slab_html(k, k == lit, tone, icons) for k in _SL.ORDER)
    notes = []
    trans = transition_line(r)
    if trans:
        notes.append(f'<span class="cn-trans">TRANSITION · {_e(trans)}</span>')
    if link:
        shown = str(link).split("://", 1)[-1]
        notes.append('<span class="cn-trans">REGIME SHARE, LEAD AND DIAGNOSTIC '
                     f'TAGS · <b>{_e(shown)}</b></span>')
    # The icon font rides with the tile, and only when it was found.
    font = (f"<style>@font-face{{font-family:'Material Icons';"
            f"font-style:normal;font-weight:400;"
            f"src:url('{_icon_font_url()}') format('woff2')}}</style>"
            if icons else "")
    return (font + '<div class="cn-regimetile">'
            '<span class="cn-regime-t">REGIME</span>'
            f'<div class="cn-slabs">{slabs}</div>'
            + (f'<div class="cn-regime-notes">{"".join(notes)}</div>'
               if notes else "")
            + '</div>')


# ── assembly (MIRRORS console_page.apply) ───────────────────────────────────
def console_html(ctx):
    """The whole Market Read section, from the same ``ctx`` shape
    ``console_page.apply`` consumes (see ``sentiment._apply``), plus
    ``page_url``, the Sentiment page's address under the slabs.

    Order is the console's: header · three cards · regime tile · footer."""
    ctx = ctx or {}
    as_of_text, stale = as_of_parts(ctx.get("as_of"), ctx.get("now_utc"))
    warn = _P["warning"] if stale else _P["accent"]
    points = ctx.get("regime_points") or []
    header = (
        '<div class="cn-head">'
        '<div class="cn-head-l">'
        f'<i class="cn-dot" style="background:{_P["accent"]};'
        f'{_glow(_P["accent"], px=12, alpha=0.9)}"></i>'
        # "MARKET READ" keeps the section's own name (what the doc has always
        # called it); the eyebrow names the screen it mirrors so a reader can
        # find the same numbers in the app.
        '<span class="cn-title">MARKET READ</span>'
        '<span class="cn-sub">MARKET REGIME CONSOLE · SENTIMENT · TREND · '
        'SIGNALS · REGIME</span>'
        '</div><div class="cn-head-r">'
        + _chip_box("SESSION", ctx.get("session") or session_chip(ctx.get("now_ct")),
                    _P["line"], accent=False)
        + _chip_box("DATA AS OF", as_of_text, warn)
        + '</div></div>')
    cards = (
        '<div class="cn-cards">'
        + sentiment_card_html(ctx.get("sent_arcs"), ctx.get("bias"),
                              ctx.get("total"), ctx.get("confidence"),
                              size=ctx.get("size"))
        + trend_card_html(ctx.get("trend_arcs"), ctx.get("trend_short"),
                          ctx.get("trend_verdict"), ctx.get("trend_guidance"))
        + signals_card_html(ctx.get("signal_rows"), ctx.get("velocity_values"),
                            ctx.get("divergence_detail"),
                            derived=ctx.get("momentum_derived"))
        + '</div>')
    block = regime_tile_html(ctx.get("regime"), ctx.get("page_url") or "")
    footer = (f'<div class="cn-footer"><span>{_e(footer_summary(points))}</span>'
              f'<span>{_e(site_nav.DISCLAIMER_SHORT.upper())}</span></div>')
    return f'<div class="cn">{header}{cards}{block}{footer}</div>'


# ── CSS ─────────────────────────────────────────────────────────────────────
# The console's own measurements, unchanged: it is designed on a 1440px canvas
# and the doc's content box is 1320px, so the px sizes transfer 1:1. Square
# corners throughout — that is the console's language, not a default.
_L = _P["line"]
CONSOLE_CSS = f"""
.cn{{background:{_P['page_bg']};
  background-image:radial-gradient(1200px 700px at 22% 10%,{_P['wash']},{_P['page_bg']} 62%);
  border:1px solid {_alpha_hex(_L, ALPHA['border'])};
  padding:26px;margin-top:14px;display:flex;flex-direction:column;gap:22px;
  color:{_P['text_primary']};line-height:1.5}}
/* Every <span>/<i>/<b> below that needs a box gets its OWN display rule. A
   blanket `.cn span{{display:inline-block}}` was tried first and is a TRAP: at
   specificity (0,1,1) it out-ranks every single-class rule after it, so
   `.cn-sname{{display:flex}}` silently lost and the share rows stacked their
   swatch above the name — correct HTML, correct-looking CSS, wrong render. */
/* header */
.cn-head{{display:flex;align-items:flex-end;justify-content:space-between;gap:20px;
  border-bottom:1px solid {_alpha_hex(_P['accent'], ALPHA['rule'])};padding-bottom:16px}}
.cn-head-l{{display:flex;flex-wrap:wrap;align-items:center;gap:0 12px}}
.cn-dot{{width:10px;height:10px;border-radius:50%;flex:0 0 auto}}
.cn-title{{font-family:{DISPLAY_FONT};font-size:30px;font-weight:700;
  letter-spacing:.16em;color:{_P['text_primary']};line-height:1.1}}
.cn-sub{{width:100%;padding-left:22px;font-size:11.5px;letter-spacing:.24em;
  color:{_P['text_muted']};margin-top:3px}}
.cn-head-r{{display:flex;gap:10px;flex:0 0 auto}}
.cn-chipbox{{display:flex;flex-direction:column;gap:2px;padding:9px 14px;
  border:1px solid}}
.cn-chipbox-l{{font-size:9.5px;letter-spacing:.22em}}
.cn-chipbox-v{{font-size:13px}}
/* cards row */
.cn-cards{{display:flex;gap:20px;align-items:stretch}}
.cn-card{{flex:1 1 0;min-width:0;display:flex;flex-direction:column;gap:18px;
  padding:20px 20px 22px;
  background:linear-gradient(160deg,{_alpha_hex(_P['card_from'], ALPHA['card'])},
    {_alpha_hex(_P['card_to'], ALPHA['card'])});
  border:1px solid {_alpha_hex(_L, ALPHA['border'])}}}
.cn-card-sig{{flex:1.05 1 0;gap:16px}}
.cn-card-h{{display:flex;align-items:baseline;justify-content:space-between;gap:10px}}
.cn-card-t{{font-family:{DISPLAY_FONT};font-size:19px;font-weight:700;
  letter-spacing:.16em;color:{_P['text_primary']}}}
.cn-card-meta{{font-size:10px;letter-spacing:.18em;color:{_P['text_dim']}}}
/* the Desk's gauge and the reading line under it (MIRRORS console_cards) */
.cn-gauge{{width:100%;max-width:400px;align-self:center}}
.cn-gauge svg{{display:block;width:100%;height:auto}}
.cn-reading{{display:flex;align-items:center;justify-content:center;gap:12px;
  flex-wrap:wrap}}
.cn-pill{{border:1px solid;padding:4px 10px;font-size:12px;letter-spacing:.16em}}
.cn-horizons{{font-size:13px;letter-spacing:.06em;color:{_P['text_primary']}}}
/* card footers — mt:auto keeps the three cards' baselines aligned */
.cn-foot{{margin-top:auto;display:flex;flex-direction:column;gap:9px}}
.cn-foot-h{{display:flex;align-items:baseline;justify-content:space-between;
  font-size:10px;letter-spacing:.22em;color:{_P['text_dim']}}}
.cn-foot-h span:last-child{{font-size:13px;letter-spacing:0}}
.cn-seg{{display:flex;gap:3px;height:10px}}
.cn-seg i{{flex:1 1 0;height:100%}}
/* trend verdict */
.cn-verdict-box{{display:flex;flex-direction:column;gap:6px;padding:12px 14px;
  border-left:3px solid}}
.cn-verdict{{font-family:{DISPLAY_FONT};font-size:19px;font-weight:700;
  letter-spacing:.1em}}
.cn-guidance{{font-size:11.5px;line-height:1.55;color:{_P['text_secondary']}}}
/* signals 2x2 */
.cn-siggrid{{display:grid;grid-template-columns:1fr 1fr;gap:1px;
  background:{_alpha_hex(_L, ALPHA['hairline'])};
  border:1px solid {_alpha_hex(_L, ALPHA['border'])}}}
.cn-sig{{display:flex;flex-direction:column;gap:6px;padding:16px 16px 14px;min-width:0}}
.cn-sig-l{{font-size:9.5px;letter-spacing:.24em;color:{_P['text_label']}}}
.cn-sig-v{{font-family:{DISPLAY_FONT};font-size:32px;font-weight:700;
  letter-spacing:.06em;line-height:1.1;white-space:nowrap;overflow:hidden;
  text-overflow:ellipsis;max-width:100%}}
.cn-sig-d{{font-size:9.5px;letter-spacing:.16em;color:{_P['text_muted']}}}
/* signed ROC / z meters */
.cn-roc{{display:flex;flex-direction:column;gap:12px}}
.cn-roc-h{{font-size:10px;letter-spacing:.24em;color:{_P['text_dim']}}}
.cn-bi{{display:flex;align-items:center;gap:12px}}
.cn-bi-l{{width:46px;flex:0 0 46px;font-size:10px;color:{_P['text_muted']}}}
.cn-bi-v{{width:46px;flex:0 0 46px;text-align:right;font-size:13px}}
.cn-bi-track{{position:relative;display:block;flex:1 1 auto;height:8px;
  background:{_alpha_hex(_L, ALPHA['track'])};
  border:1px solid {_alpha_hex(_L, ALPHA['track_border'])}}}
.cn-bi-zero{{position:absolute;left:50%;width:1px;top:-3px;bottom:-3px;
  background:{_alpha_hex(_L, 0.5)}}}
.cn-bi-fill{{position:absolute;top:0;bottom:0}}
/* divergence alert */
.cn-diverge{{display:flex;align-items:center;gap:16px;padding:12px 14px;
  border:1px solid}}
.cn-diverge-t{{display:flex;flex-direction:column;gap:4px;flex:1 1 auto;min-width:0}}
.cn-diverge-h{{font-size:9.5px;letter-spacing:.24em}}
.cn-diverge-b{{font-size:11.5px}}
.cn-diverge-bars{{display:flex;align-items:flex-end;gap:4px;height:30px;flex:0 0 auto}}
.cn-diverge-bars i{{width:9px}}
/* the Regime tile (MIRRORS pages/regime_strip.py; values shared.regime_slabs) */
.cn-regimetile{{position:relative;display:flex;flex-direction:column;gap:0;
  padding:2px 4px 8px;
  background:linear-gradient(160deg,{_alpha_hex(_P['card_from'], ALPHA['card'])},
    {_alpha_hex(_P['card_to'], ALPHA['card'])});
  border:1px solid {_alpha_hex(_L, ALPHA['border'])}}}
.cn-regime-t{{position:absolute;top:8px;left:12px;font-size:12px;line-height:1;
  font-weight:700;letter-spacing:.16em;color:{_P['text_primary']}}}
.cn-slabs{{display:flex;gap:4px;align-items:stretch;height:150px;
  padding:24px 8px 18px}}
.cn-slab{{position:relative;flex:1 1 0;min-width:0;height:100%}}
.cn-slab-b{{position:absolute;inset:0;overflow:hidden}}
.cn-slab-b i{{position:absolute;display:block}}
.cn-slab-face{{inset:0}}
.cn-slab-bevel{{left:0;right:0;top:0;height:9px;background:linear-gradient(180deg,
  rgba(255,255,255,.35),rgba(255,255,255,.05))}}
.cn-slab-edge{{left:0;right:0;top:0;height:1px;background:rgba(255,255,255,.55)}}
.cn-slab-sheen{{left:0;right:0;top:9px;height:38%;background:linear-gradient(180deg,
  rgba(255,255,255,.15),transparent)}}
.cn-slab-lip{{left:0;right:0;bottom:0;height:8px;background:linear-gradient(180deg,
  rgba(0,0,0,.3),rgba(0,0,0,.65));border-top:1px solid rgba(255,255,255,.1)}}
.cn-slab-sides{{inset:0;box-shadow:inset 2px 0 2px rgba(255,255,255,.18),
  inset -2px 0 3px rgba(0,0,0,.5)}}
.cn-slab-floor{{position:absolute;display:block;left:6%;right:6%;top:100%;
  margin-top:4px;height:20px;filter:blur(5px)}}
.cn-slab-w{{position:relative;height:100%;display:flex;flex-direction:column;
  align-items:center;justify-content:center;gap:4px;padding:10px 5px 9px}}
.cn-slab-ico{{font-family:'Material Icons';font-size:24px;line-height:1;
  font-weight:normal;font-style:normal;letter-spacing:normal;
  font-feature-settings:'liga';-webkit-font-feature-settings:'liga'}}
.cn-slab-n{{font-size:17px;line-height:1;font-weight:700;letter-spacing:.03em;
  text-transform:uppercase;text-align:center}}
.cn-slab-g{{font-size:11px;line-height:1.15;font-weight:600;letter-spacing:.03em;
  text-transform:uppercase;text-align:center}}
.cn-regime-notes{{display:flex;flex-direction:column;gap:4px;padding:6px 12px 4px}}
.cn-trans{{font-size:10px;letter-spacing:.18em;color:{_P['text_muted']}}}
.cn-trans b{{font-weight:600;letter-spacing:.06em;color:{_P['accent']}}}
/* footer */
.cn-footer{{display:flex;align-items:center;justify-content:space-between;gap:16px;
  border-top:1px solid {_alpha_hex(_P['accent'], ALPHA['rule'])};padding-top:14px;
  font-size:10.5px;letter-spacing:.2em}}
.cn-footer span:first-child{{color:{_P['text_dim']}}}
.cn-footer span:last-child{{color:{_P['text_faint']}}}
"""
