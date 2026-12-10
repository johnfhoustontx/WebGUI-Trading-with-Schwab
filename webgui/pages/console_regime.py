"""The console's regime block — the Desk's five regime slabs, and under them,
collapsed, the lead pair, the diagnostic tags, the regime share table and the
3-up callout strip.

Design: docs/design/2026-08-14-market-regime-console/README.md.

Most of the logic already existed: ``regime_mix.rank_rows`` (ranking, share bars
normalised to the leader, self-scaled sparklines, change-vs-open, the dormant
state) and ``regime_mix.lead_margin`` (which returns exactly the
LEAD / TIGHTEST TODAY pair). This module is the console's presentation of it.

The round confidence dial (``render_dial_card``) was replaced on 2026-12-10, by
request, by the Desk's Regime tile (``pages.regime_strip``): five slabs with
the committed regime lit. The share table and everything that read it went
into an expander under the slabs, closed by default. The tile and the expander
are MOUNTED ONCE (``mount_regime_tile``) and painted in place
(``paint_regime_tile``): the console rebuilds its cards on every version bump,
and a rebuilt tile would replay its sweep and close what the operator opened.
"""
from pages import console as K
from pages import regime_mix as RM
from pages import regime_strip as RS
from pages import ui_kit as kit
from pages.ui_guard import guard
from pages.console_cards import CLOSE_META, PILL_TIP_PROPS
from pages.options import theme
from shared import console_read as _cr  # the console's read, shared with the pushed image

_C = theme.CONSOLE_COLORS
# The APP's card since 2026-09-19 (the consistency standard): its ground, its
# border, its 12px radius and its px-4 py-3.5, in place of the console's own
# gradient card, square corners and 20-24px padding. Taken from ``console`` so
# the three modules that draw this screen cannot drift apart.
_CARD = f"{K.CARD} overflow-hidden w-full"

# The share table's columns. Fixed name/spark/change cells with the bar flexing,
# and the HEAD ROW USES THE SAME GRID as the data rows — that alignment is the
# handoff's own instruction, and it is the thing that breaks first if the two
# ever drift apart.
GRID = "grid grid-cols-[190px_1fr_132px_74px] gap-[26px] items-center w-full"

SPARK_W, SPARK_H = 132, 34


def regime_name(regime):
    """The displayed Market Regime word for a ``cache:sentiment:regime`` payload.

    Extracted from ``render_dial_card`` (where it was one inline expression) so
    the Desk can print the SAME word this console prints. It is the only
    derivation of that word page-side, and it must stay that way: two screens
    deriving one verdict independently is exactly how ``/sentiment/sectors`` and
    ``/sentiment/rotation`` came to print opposite regimes.

    How the three fields interact — worth stating, because it is not what the
    field names suggest:

    * ``label`` is the service's own pre-rendered word and wins outright. It
      already carries the direction adornment (Rallying / Retreating / …), which
      nothing here could reconstruct.
    * ``committed_label`` is the raw regime KEY, and is the fallback for a
      payload with no rendered label (an older writer, a hand-built dict).
    * ``unclear`` does NOT participate. It means ``confidence <
      UNCLEAR_FLOOR``, and the hysteresis commit exists precisely so a
      weak-evidence sample does not blank a regime that is still in force. The
      console withholds the CONFIDENCE on such a sample (the dial gets ``None``)
      while keeping the word. A fully unclear read reaches "Unclear" anyway —
      the service's own unclear shell publishes ``label="Unclear"`` with no
      commit, and an empty pair falls through to it here.

    Never raises; a missing / malformed payload reads "Unclear".
    """
    return _cr.regime_name(regime)


def regime_hex(key, share):
    """A regime's colour, muted when it holds nothing.

    The dormant state is signalled on THREE channels — muted colour, no glow,
    and a dashed flat sparkline — because at 0.0% there is no bar length left to
    carry the meaning."""
    if K._safe(share) is not None and K._safe(share) <= 0.0:
        return _C["regime_zero"]
    return _C["regimes"].get(key, K._ABSENT)


def sparkline_svg(series, color, dashed=False, width=SPARK_W, height=SPARK_H):
    """One row's intraday sparkline, scaled to its OWN range.

    A dead-flat series draws a dashed rule down the middle rather than an
    auto-scaled line — scaling a constant to its own range would amplify
    floating-point dust into a convincing squiggle. (Same rule as the ranked
    panel this replaces.)

    ``preserveAspectRatio="none"`` so the polyline fills the cell exactly, per
    the handoff.
    """
    pts = [K._safe(v) or 0.0 for v in (series or [])]
    head = (f'<svg xmlns="http://www.w3.org/2000/svg" '
            f'viewBox="0 0 {width} {height}" width="100%" height="{height}" '
            f'preserveAspectRatio="none">')
    lo, hi = (min(pts), max(pts)) if pts else (0.0, 0.0)
    if dashed or len(pts) < 2 or (hi - lo) < 1e-9:
        mid = height / 2.0
        return (head + f'<path d="M 0 {mid} L {width} {mid}" fill="none" '
                f'stroke="{color}" stroke-width="1.6" opacity="0.45" '
                f'stroke-dasharray="3 4"/></svg>')
    dx = width / (len(pts) - 1)
    coords = " ".join(
        f"{i * dx:.1f},{height - (v - lo) / (hi - lo) * height:.1f}"
        for i, v in enumerate(pts))
    return (head + f'<polyline points="{coords}" fill="none" '
            f'stroke="{color}" stroke-width="1.6" stroke-linejoin="round"/>'
            f'</svg>')


def change_text(row):
    """"+2.00pp" / "−8.40pp", or an em-dash for a band that never moved
    (shared.console_read.change_pp, which the pushed image prints too)."""
    text, tone = _cr.change_pp(row)
    return text, {"pos": _C["positive"], "neg": _C["negative"]}.get(tone, K._ABSENT)


# --- 5.3 the regime tile ----------------------------------------------------
# The Desk's slab tile, in the app's card: its ground and border and its 12px
# radius taken directly, NOT ``K.CARD``, whose ``px-4 py-3.5`` would tie with
# this tile's own padding at equal specificity (the Desk's ``_TILE`` note).
TILE = (f"{K.CELL} border {K.RULE} rounded-[12px] relative w-full gap-0 "
        f"overflow-hidden px-[4px] pt-[2px] pb-[6px]")
STRIP = "relative w-full min-h-[170px] gap-0 cursor-pointer"
TILE_TITLE = (f"absolute top-[8px] left-[12px] text-[12px] leading-none "
              f"font-bold tracking-[.16em] {K.TXT}")
# Above the lit slab: Stressed, at the right end, rises into this line and
# its glow would wash the note out (seen on the harness, 2026-12-10).
TILE_META = f"absolute top-[4px] right-[12px] z-10 {CLOSE_META}"
EXPANDER_TITLE = "Regime share, lead and diagnostic tags"
BODY = ("grid grid-cols-[minmax(340px,396px)_1fr] gap-[22px] w-full "
        "items-start pb-3")


def mount_regime_tile():
    """The tile, all five slabs dim, and the closed expander under them.
    Returns the handle ``paint_regime_tile`` updates: ``strip`` (the
    ``regime_strip`` handle), ``meta`` (the as-of note), ``expansion``,
    ``body`` (the expander's rebuilt inside) and ``toggle``."""
    from nicegui import ui
    handle = {}

    @guard
    def _toggle(_e=None):
        exp = handle["expansion"]
        exp.value = not exp.value

    with ui.column().classes(TILE):
        handle["strip"] = RS.mount(STRIP, TILE_TITLE, "REGIME",
                                   PILL_TIP_PROPS, _toggle)
        handle["meta"] = ui.label("").classes(TILE_META)
        with kit.expansion(EXPANDER_TITLE, icon="leaderboard").classes(
                "px-3") as exp:
            handle["body"] = ui.column().classes("w-full gap-0")
    handle["expansion"] = exp
    handle["toggle"] = _toggle
    return handle


def paint_regime_tile(handle, regime, points, close=""):
    """Light the committed regime (``regime_strip.paint`` runs the sweep only
    on a first paint or a changed commit), set the as-of note, and rebuild the
    expander's inside: the lead pair and the tags on the left, the share table
    and its callouts on the right. The expander keeps its open/closed state."""
    from nicegui import ui
    RS.paint(handle["strip"], RS.regime_strip(RS.display(regime)))
    handle["meta"].text = close or ""
    body = handle["body"]
    body.clear()
    with body:
        with ui.element("div").classes(BODY):
            with ui.column().classes("gap-[22px] w-full"):
                render_lead_card(points)
                render_tags_card(_evidence(regime))
            with ui.column().classes("gap-[22px] w-full"):
                render_share_table(points)
                render_callouts(points)


def _evidence(regime):
    """Tier 2's structured evidence, with a graceful fall back to the flat list
    for a payload published before ``evidence_detail`` existed (the regime view
    is RTH-gated, so a stale overnight snapshot really can lack it)."""
    r = regime if isinstance(regime, dict) else {}
    detail = r.get("evidence_detail")
    if isinstance(detail, list) and detail:
        return detail
    return [{"text": str(t), "regime": "", "severity": "info"}
            for t in (r.get("evidence") or [])]


def render_lead_card(points):
    """LEAD / TIGHTEST TODAY — how far the leader is ahead of the runner-up,
    and the closest the two came today. The pair the dial card carried."""
    from nicegui import ui
    rows = RM.rank_rows(points)
    _key, margin, tightest = RM.lead_margin(points)
    runner = rows[1]["label"] if len(rows) > 1 else "—"
    with ui.column().classes(f"{_CARD} gap-3"):
        ui.label("REGIME LEAD").classes(
            f"text-[10px] tracking-[.26em] {K.DIM}")
        with ui.element("div").classes(
                f"grid grid-cols-2 gap-px w-full {K.HAIRLINE} "
                f"border {K.RULE}"):
            _stat("LEAD",
                  "—" if margin is None else f"+{margin * 100:.2f} pp",
                  f"over {runner}")
            _stat("TIGHTEST TODAY",
                  "—" if tightest is None else f"{tightest * 100:.2f} pp",
                  "intraday minimum")


def _stat(label, value, note):
    from nicegui import ui
    with ui.column().classes(f"gap-1 px-3 py-[10px] {K.CELL}"):
        ui.label(label).classes(f"text-[10px] tracking-[.2em] {K.DIM}")
        ui.label(value).classes(f"text-[17px] {K.TXT}")
        ui.label(note).classes(f"text-[10px] {K.MUTED}")


# --- 5.4 diagnostic tags ----------------------------------------------------
def render_tags_card(evidence_detail):
    """The classifier's evidence as chips, split info/warn.

    Severity is Tier 2's (``warn`` = a choppy/crisis scorer produced the line),
    not a guess made from the wording here."""
    from nicegui import ui
    tags = [t for t in (evidence_detail or []) if isinstance(t, dict)]
    with ui.column().classes(f"{_CARD} gap-3"):
        with ui.row().classes("items-baseline justify-between w-full"):
            ui.label("DIAGNOSTIC TAGS").classes(
                f"text-[10px] tracking-[.26em] {K.DIM}")
            ui.label(f"{len(tags)} ACTIVE").classes(
                f"text-[10px] text-[{_C['accent']}]")
        if not tags:
            ui.label("No active tags").classes(f"text-[12px] {K.MUTED}")
            return
        with ui.row().classes("flex-wrap gap-2 w-full"):
            for tag in tags:
                K.mount_chip(tag.get("text"), tag.get("severity", "info"))


# --- 5.2 share table --------------------------------------------------------
def render_share_table(points):
    """One row per regime, ranked, with share bar / sparkline / change."""
    from nicegui import ui
    rows = RM.rank_rows(points) if RM.session_points(points) else []
    with ui.column().classes(f"{_CARD} gap-3"):
        with ui.column().classes(
                f"gap-3 w-full border-b {K.RULE} pb-[10px]"):
            with ui.row().classes("items-baseline justify-between w-full"):
                ui.label("REGIME SHARE").classes(
                    f"text-[20px] font-bold tracking-[.16em] "
                    f"{K.TXT}")
                ui.label("BY SHARE · CHANGE VS OPEN").classes(
                    f"text-[10px] tracking-[.2em] whitespace-nowrap "
                    f"{K.DIM}")
            # Same grid as the data rows — that is what keeps the labels over
            # their columns.
            with ui.element("div").classes(GRID):
                ui.element("div")
                for text, extra in (("SHARE", ""), ("TODAY", ""),
                                    ("CHANGE", "text-right")):
                    ui.label(text).classes(
                        f"text-[10px] tracking-[.2em] {K.DIM} {extra}")
        if not rows:
            ui.label("Waiting for regime…").classes(
                f"text-[12px] {K.MUTED} py-4")
            return
        lead = rows[0]["now"]
        for row in rows:
            _share_row(row, lead)


def _share_row(row, lead):
    from nicegui import ui
    hexv = regime_hex(row["key"], row["now"])
    zero = K._safe(row["now"]) <= 0.0
    with ui.element("div").classes(
            f"{GRID} py-[15px] border-b {K.RULE}"):
        with ui.row().classes("items-center gap-3"):
            ui.element("div").classes(
                f"w-[8px] h-[26px] shrink-0 bg-[{hexv}] "
                + ("" if zero else theme.console_glow(hexv, px=10, alpha=0.45)))
            with ui.column().classes("gap-[2px] min-w-0"):
                ui.label(row["label"].upper()).classes(
                    f"text-[19px] font-semibold "
                    f"tracking-[.1em] {K.TXT}")
                ui.label(RM.regime_note(row)).classes(
                    f"text-[10px] tracking-[.16em] {K.DIM}")
        with ui.row().classes("items-center gap-3 w-full"):
            ui.label(f"{row['now'] * 100:.2f}%").classes(
                f"w-[74px] shrink-0 text-[20px] font-medium text-[{hexv}]")
            with ui.element("div").classes(
                    f"flex-1 h-[12px] {K.track_classes()}"):
                if not zero and lead > 0:
                    ui.element("div").classes(
                        f"absolute left-0 top-0 bottom-0 bg-[{hexv}] "
                        f"{K.width_class(row['now'] / lead * 100)} "
                        f"{theme.console_glow(hexv, px=14, alpha=0.45)}")
        ui.html(sparkline_svg(row["series"], hexv,
                              dashed=row["flat"] or zero)).classes("w-full")
        text, chex = change_text(row)
        ui.label(text).classes(f"text-[15px] text-right text-[{chex}]")


# --- 5.5 callout strip ------------------------------------------------------
def render_callouts(points):
    """DOMINANT / BIGGEST MOVE / EMERGING — the day's regime story in three."""
    from nicegui import ui
    c = RM.callouts(points)
    items = [
        ("DOMINANT", c["dominant"], _dominant_note(points, c["dominant"])),
        ("BIGGEST MOVE", c["biggest_move"], _move_note(c["biggest_move"])),
        ("EMERGING", c["emerging"], _emerging_note(c["emerging"])),
    ]
    with ui.element("div").classes(
            f"grid grid-cols-3 gap-px w-full {K.HAIRLINE} "
            f"border {K.RULE}"):
        for kicker, row, note in items:
            with ui.column().classes(f"gap-1 px-[18px] py-4 {K.CELL}"):
                ui.label(kicker).classes(
                    f"text-[10px] tracking-[.22em] {K.DIM}")
                ui.label((row["label"] if row else "—").upper()).classes(
                    f"text-[22px] font-bold tracking-[.12em] "
                    + (f"text-[{regime_hex(row['key'], row['now'])}]"
                       if row else K.MUTED))
                ui.label(note).classes(f"text-[11px] {K.MUTED}")


def _dominant_note(points, row):
    if not row:
        return "no reading yet"
    _key, margin, _tight = RM.lead_margin(points)
    lead = "" if margin is None else f" · leads by {margin * 100:.2f} pp"
    return f"{row['now'] * 100:.2f}% share{lead}"


def _move_note(row):
    if not row:
        return "—"
    text, _hex = change_text(row)
    if row["change"] < 0:
        return f"{text} · share rotating out"
    return f"{text} · share building"


def _emerging_note(row):
    if not row:
        return "nothing rising"
    text, _hex = change_text(row)
    opened = (row["series"][0] if row["series"] else 0.0)
    if opened <= RM._EMERGING_FLOOR:
        return f"{text} from zero · watch"
    return f"{text} · building"
