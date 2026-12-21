"""Bull / Bear Map (/sentiment/bullbear) — where the market is strong and weak.

Tier-1 reader over one view, ``cache:sentiment:bullbear`` — the nightly momentum
cascade merged with one batched quote call by
``services/sentiment_svc/compute.bullbear_view``. The arithmetic, ordering and
colours are pure in ``pages/bullbear.py``; this module holds widgets, wiring, and
the two things only a page knows: the unit the score axes display in, and which
element repaints when.

**Two clocks, two repaint paths, and they are the same distinction.** The scores
are last night's cascade, the day-moves seconds old, so a version change carrying
only new quotes reprices the day cells IN PLACE — rebuilding would collapse every
branch the reader had opened, twice a minute. Only ``scores_signature`` rebuilds.

**No regime verdict, anywhere.** ``/sentiment/sectors`` and ``/sentiment/rotation``
already print opposite risk-on/risk-off headlines off quantities that are not
commensurable (CLAUDE.md: +0.37 "Risk-on" beside −1.52 "Risk-off", 2026-08-17).
This page counts the rows on screen and stops; the payload carries ``regime`` and
this module never reads it.
See docs/plans/2026-08-19-bull-bear-map-design.md.

**On the page kit since 2026-09-19** (the consistency standard,
``docs/plans/2026-09-19-app-ui-consistency-design.md``): the header line carries
the name and the Updated stamp, and ONE ``kit.region`` covers the grid a repaint
replaces. The page's own ground, its two faces and the rotation family's
warm-neutral ladder are gone; it wears the app surface like every other screen.

⚠ **Three things the kit did NOT take, each for its own reason.** The two clocks
stay in the BODY as the status line: neither is this page's freshness — one dates
last night's cascade and the other the live quote batch, they fail separately,
and ``quotes_lbl`` recolours when the quote call raised, which a stamp cannot
express. ``ui.add_css(_BULLBEAR_CSS)`` stays, and so does the ``bullbear`` scope
class on the kit's page column: that block is Quasar-internal expansion DOM with
no colour, font or background in it — the documented escape hatch — and dropping
the class as "chrome" would take the padding fix with it. And every ``TONE``
tone, every breadth hue and ``bullbear.quadrant_class`` is DATA, untouched.

⚠ **This page's wait scrim was already right, and the conversion preserved it.**
``build_busy`` hung it on ``scroll_box`` while ``_rebuild`` cleared ``rows_box``
underneath — which is precisely the ``outer`` / ``content`` split ``kit.region``
formalises, so the scroller moves INSIDE ``region.content`` rather than becoming
it. The sibling rotation screens each had the bug this page did not.
"""
import screen_names
import datetime
from time import monotonic

import bus_client
from nicegui import ui
from pages import bullbear as B
from pages import ui_kit as kit
from pages.options import theme
from pages.rotation_view import TONE
from pages.ui_guard import guard

VIEW = "sentiment:bullbear"

# The three level names, in the order ``compute.BULLBEAR_LEVELS`` writes them.
LEVELS = ("sector", "industry", "stock")

WAITING = ("No Bull / Bear map yet — nothing has been published. The tree is "
           "rebuilt by the nightly cascade at 16:20 CT.")
NO_SCORES = "Scores not yet computed"
NO_QUOTES = ("Live quotes unavailable — the day-move column is empty. The "
             "scores, quadrants and breadth below are unaffected.")
NOTHING_CHANGED = "Refreshed — the map was already current."
NO_INDUSTRIES = "No scored sub-industries in this sector"
NO_STOCKS = "No scored member stocks"
ORPHANS = "Not in a scored sub-industry"

# How long a Refresh may still be in flight. It has to be a clock, because on a
# frozen tape there is no ack to wait for: ``handlers.publish_bullbear`` carries
# the STORED ``quoted_at`` forward when only the stamp moved, so
# ``cache_set(skip_unchanged=True)`` short-circuits and the VERSION does not
# move — which is the only thing ``_maybe_repaint`` watches. ⚠ ``{key}:ts`` DOES
# move: ``cache_set`` refreshes the freshness stamp on a skipped publish
# deliberately, so a publisher whose data legitimately stops moving does not
# look dead. So the header's Updated stamp advances on exactly the refresh this
# clock has to dismiss by hand, and the two are saying different true things:
# "confirmed current just now" and "nothing here changed". Sized for the round
# trip (consume the command, one batched /quotes, publish) with room to spare,
# since dismissing before the data can arrive would say "finished" while the
# work is still running.
REFRESH_WAIT_SEC = 8.0


# ── formatting and repaint arithmetic (pure, so the tests need no browser) ───
def as_percent(fraction):
    """A cascade fraction -> a signed percent string, or the absent marker.

    ``raw.trend`` and ``raw.excess`` are FRACTIONS (in
    ``sentiment-dashboard/scoring/momentum``, ``exp(slope*252)-1`` scaled by R²
    and a difference of two ``_pct_return`` values) while ``day_pct`` is already
    a percent. Guarding None suffices: the only caller feeds ``B.row_axes``.
    """
    return B.NO_READING if fraction is None else B.signed_pct(fraction * 100.0)


def day_tone(day_pct):
    """The Today cell's tone, read off the digits ``signed_pct`` will print.

    Taking the raw float would paint a cell green while the number beside it
    reads "0.00%"; deriving it from the formatter stops the two disagreeing.
    """
    return {"+": "up", "-": "down"}.get(B.signed_pct(day_pct)[:1], "flat")


def headline_line(sector_rows, live=False):
    """The count headline, pluralised here because ``B.headline`` will not.

    It renders ``noun`` verbatim and would emit "1 of 1 sectors". Its empty
    string on an empty payload is deliberate too — ``_rebuild`` substitutes
    :data:`WAITING` rather than leave a blank strip.

    ``live`` forwards to :func:`bullbear.quadrant_counts` — this page always
    counts the quarter, but the Desk strip counts today once the bell has rung
    and must not grow a second copy of the pluralisation to do it.
    """
    counts = B.quadrant_counts(sector_rows, live=live)
    total = sum(counts.values())
    return B.headline(counts, "sector" if total == 1 else "sectors")


def distribution(counts):
    """The count strip: the four quadrants always, ``unknown`` only when real.

    The four stay at zero because an EMPTY trap bucket is itself a reading — drop
    it and "nothing is falling but leading" is indistinguishable from "that
    bucket was not counted". ``unknown`` is the absence of a quadrant, not a
    fifth, so it earns a chip only when something really went unscored.
    """
    out = [(q, counts.get(q, 0)) for q in B.QUADRANTS if q != "unknown"]
    if counts.get("unknown"):
        out.append(("unknown", counts["unknown"]))
    return out


def _clock_time(stamp):
    """The wall-clock time out of an ISO stamp, or the stamp verbatim.

    ``compute.bullbear_view`` stamps ``now().astimezone().isoformat()``, so the
    date is today's and only the time earns the space; an unparseable stamp
    renders raw, since showing what was published beats claiming nothing was.
    """
    try:
        return datetime.datetime.fromisoformat(str(stamp)).strftime("%H:%M:%S")
    except (TypeError, ValueError):
        return str(stamp)


def clocks(payload):
    """``(scores line, quotes line)`` — two clocks, dating two different things.

    They fail separately as well as tick separately: ``compute.bullbear_view``
    leaves ``quoted_at`` None when the quote call raised and ships the tree
    regardless, so a None there costs one column. Calling the page stale would
    send a reader away from scores that are perfectly good.
    """
    payload = payload or {}
    date = payload.get("session_date")
    stamp = payload.get("quoted_at")
    return (f"Scores as of {date}" if date else NO_SCORES,
            f"Quotes {_clock_time(stamp)}" if stamp else NO_QUOTES)


def day_map(levels):
    """``{(level, symbol): day_pct}`` — the live layer, flattened.

    Keyed by level AND symbol: an industry ETF is usually a scored stock too
    (``compute.bullbear_symbols`` dedups the quote call for that reason), so a
    symbol alone lets one row's move overwrite another's.
    """
    out = {}
    for level in LEVELS:
        for row in (levels or {}).get(level) or []:
            symbol = (row or {}).get("symbol")
            if symbol:
                out[(level, symbol)] = (row or {}).get("day_pct")
    return out


def scores_signature(payload):
    """What must move before the tree is rebuilt rather than repriced.

    The two score clocks plus the sector axes — the axes because a rescore
    landing on the same ``computed_at`` must still redraw, sector-only because
    all three levels come out of ONE cascade (``compute.bullbear_view`` copies
    ``momentum["levels"]`` wholesale).
    """
    payload = payload or {}
    rows = (payload.get("levels") or {}).get("sector") or []
    return (payload.get("session_date"), payload.get("computed_at"),
            tuple((r or {}).get("symbol") for r in rows),
            tuple(B.row_axes(r) for r in rows))


# ── the look ─────────────────────────────────────────────────────────────────
# One column template for all three levels — comparing a row against its parent
# is the reason the tree nests. Indent lives in the first cell, not the template.
GRID = ("grid grid-cols-[minmax(190px,2.4fr)_150px_92px_92px_88px"
        "_minmax(120px,1fr)] w-full items-center")
MIN_W = "min-w-[880px]"

_P = theme.THEME["palette"]
# The faint end of the app's text ladder — the colour ``kit.EYEBROW`` wears.
_FAINT = f"text-[{_P['icon']}]"
# Chart furniture, not data. A row hairline and the breadth groove draw a FRAME,
# so they take app border tokens — and the column-header rule sits one step
# brighter, on the button border, for the reason Task 1 gave the RRG's
# crosshair: it marks a structural boundary, where a row hairline only separates
# two rows of the same kind.
_ROW_EDGE = f"border-[{_P['card_border']}]"
_HEAD_RULE = f"border-[{_P['btn_border']}]"
_TRACK = f"bg-[{_P['card_border']}]"

# ``tabular-nums`` is what aligns the digits down a column; it is a numeric
# variant of whatever face is in use, so the band stays aligned on the app font
# now that the page-scoped mono face is gone.
_NUM = "tabular-nums text-right pr-4 leading-none whitespace-nowrap"
_CAPTION = (f"{_FAINT} text-[10px] tracking-[.2em] uppercase "
            "leading-none whitespace-nowrap")
_CHIP = ("border rounded-full px-2.5 py-[3px] text-[10px] tracking-[.06em] "
         "leading-none whitespace-nowrap")

# Day-move tone: three static classes, swapped with ``.classes(remove=…)`` so a
# reprice cannot stack two colours on one cell.
_DAY_TXT = {tone: TONE[tone]["txt"] for tone in ("up", "down", "flat")}
_DAY_TXT_ALL = " ".join(dict.fromkeys(_DAY_TXT.values()))

# Breadth fill: thin takes the risk-off hue — a row rising on a quarter of its
# constituents is the qualifier this bar exists to draw.
_BREADTH_FILL = {True: TONE["down"]["fill"], False: TONE["up"]["fill"]}

# The headline slot carries either the count or the reason there is none.
_HEADLINE = {True: f"{theme.LABEL} text-[26px] font-semibold leading-tight",
             False: f"{theme.MUTED} text-[15px] leading-snug"}
_HEADLINE_ALL = " ".join(dict.fromkeys(_HEADLINE.values()))
# ⚠ The FALSE half is DATA — a failed quote call must read red, not calm. The
# true half is the app's faint text: ``kit.status_line`` already paints it, and
# it is named here so the ``remove=`` set can take it off again.
_QUOTES_TXT = {True: _FAINT, False: TONE["down"]["txt"]}
_QUOTES_ALL = " ".join(dict.fromkeys(_QUOTES_TXT.values()))

_ROW_H = {"sector": "h-[52px]", "industry": "h-[38px]", "stock": "h-[32px]"}
_ROW_INDENT = {"sector": "pl-6", "industry": "pl-12", "stock": "pl-[76px]"}
# Two text levels for three row kinds, because that is what the ladder it
# replaces actually drew: ``caption`` (L 0.52) and ``rail`` (L 0.50) were one
# fiftieth of a lightness step apart. The SIZE carries the third distinction,
# 14 / 12.5 / 12px, exactly as it did before.
_NAME_TXT = {"sector": f"{theme.LABEL} text-[14px] font-semibold",
             "industry": f"{theme.MUTED} text-[13px]",
             "stock": f"{theme.MUTED} text-[12px]"}

# The ONE escape hatch (CLAUDE.md): Quasar-internal DOM ``.classes()`` cannot
# reach. ``.q-item`` pads the expansion header 8/16px and
# ``.nicegui-expansion-content`` is a flex column with ``align-items:flex-start``
# — left alone, both push child rows out of the column grid.
_BULLBEAR_CSS = """
.bullbear .q-item { padding: 0; min-height: 0; }
.bullbear .nicegui-expansion-content { padding: 0; gap: 0; align-items: stretch; }
.bullbear .q-expansion-item__content { width: 100%; }
"""


def render():
    # Whether this render may command the sentiment service at all — resolved
    # ONCE, so the button and its handler cannot disagree. False on the public
    # live origin, where a Refresh is eleven sector chains plus their histories
    # per click against the owner's Schwab budget. See ``shell.may_enqueue``.
    import shell as _shell
    _may_enqueue = _shell.may_enqueue()

    state = {"payload": None, "ver": None, "days": {}, "cells": [], "sig": None,
             "refresh_until": None}

    # The ONE escape hatch, and the scope class it is written against. Both stay
    # — see the module docstring: Quasar-internal expansion DOM, no colour.
    ui.add_css(_BULLBEAR_CSS)

    # ── chrome ──────────────────────────────────────────────────────────────
    with kit.page().classes(add="bullbear"):
        # No description line: "where the market is strong and weak, as a tree"
        # is the opening of page_help.HELP_MD["/sentiment/bullbear"].
        #
        # stale=True — the only one of the four rotation-family screens that
        # earns it. ``_bullbear_publish_loop`` republishes every 30 s while the
        # tape is open and every 5 min when it is closed
        # (``sentiment_svc.scheduler.bullbear_due``), so both of
        # ``alerts.stale_after``'s thresholds are honest here.
        head = kit.header(screen_names.name("/sentiment/bullbear"), view=VIEW, stale=True)
        # Not drawn on the public live origin — see shell.may_enqueue.
        if _may_enqueue:
            with head.actions:
                kit.button("Refresh", kind="secondary", icon="refresh",
                           on_click=lambda: _request_refresh())

        # TWO clocks, and both stay in the body. Neither is this page's own
        # freshness, which the header stamp answers: one dates last night's
        # cascade, the other the live quote batch, they fail separately, and the
        # quotes line recolours when the quote call raised — a state a stamp has
        # no way to express.
        with kit.tour_mark(ui.row().classes("items-center w-full no-wrap gap-4"),
                           "bullbear-clocks"):
            scores_lbl = kit.status_line()
            quotes_lbl = kit.status_line()

        with kit.tour_mark(ui.column().classes("w-full gap-2.5"), "bullbear-headline"):
            headline_lbl = ui.label("").classes(_HEADLINE[True])
            sub_lbl = ui.label(
                "Counted at sector level. Expand a sector for the GICS "
                "sub-industries inside it, a sub-industry for its stocks — each level counts "
                "separately.").classes(f"{_FAINT} text-[13px] leading-snug")
            dist_box = ui.row().classes("flex-wrap gap-1.5 pt-1")

        # The spinner lives on the region's OUTER element while ``_rebuild``
        # clears ``rows_box`` well inside it — which is the split this page
        # already had (``build_busy`` on ``scroll_box``, not on ``rows_box``)
        # and the one ``kit.region`` formalises. The scroller goes INSIDE
        # ``region.content``; making the region BE the scroller would undo it.
        # The floor height a cold cache needs is the region's ``REGION_MIN_H``,
        # reserved while the spinner is up and given back after.
        grid = kit.region("Refreshing the map…")
        kit.tour_mark(grid.outer, "bullbear-tree")
        with grid.content:
            with ui.element("div").classes("w-full overflow-x-auto"):
                grid_wrap = ui.column().classes(f"{MIN_W} w-full gap-0")
                with grid_wrap:
                    with ui.element("div").classes(
                            f"{GRID} h-[34px] border-b {_HEAD_RULE}"):
                        for text, align in (
                                ("Sector · Sub-industry · Stock", "pl-6"),
                                ("Quadrant", ""), ("Trend", "text-right pr-4"),
                                ("vs SPY", "text-right pr-4"),
                                ("Today", "text-right pr-4"), ("Breadth", "")):
                            ui.label(text).classes(f"{_CAPTION} {align}")
                    rows_box = ui.column().classes("w-full gap-0")

        # Outside the scroller — a footnote sliding sideways is unreadable. The
        # window lengths (``scoring/momentum.TREND_WINDOW`` / ``RS_WINDOW``) are
        # deliberately unprinted: producer constants this page cannot verify.
        kit.tour_mark(ui.label(
            "Trend is the annualised slope of a regression through months of "
            "closes, scaled by how well the line fits. vs SPY is the excess "
            "return over the benchmark. Both are scored once a night; only "
            "Today is live.").classes(
                f"{_FAINT} text-[12px] leading-relaxed max-w-[820px]"), "bullbear-notes")

    # ── row builders (one shape, three levels) ──────────────────────────────
    def _set_day(cell, key):
        pct = state["days"].get(key)
        cell.text = B.signed_pct(pct)
        cell.classes(remove=_DAY_TXT_ALL, add=_DAY_TXT[day_tone(pct)])

    def _breadth(node):
        share = B.row_participation(node)
        width = B.breadth_width(share)
        if width is None:
            # No track AT ALL — a different drawing from an empty one. A stock
            # has no constituents, and a sector whose members were all unusable
            # has no reading; an empty groove would claim of both that nothing
            # confirms.
            ui.label(B.NO_READING).classes(f"{_FAINT} text-[11px]")
            return
        with ui.row().classes("items-center no-wrap gap-2.5 w-full pr-2"):
            with ui.element("div").classes(
                    f"h-1.5 flex-1 min-w-0 {_TRACK} rounded-full "
                    "overflow-hidden"):
                # The documented continuous-value exception: 0..100 is 101
                # classes, so this one is runtime-built. Set once (breadth is
                # nightly), so unlike the day tone there is nothing to
                # ``remove=``.
                ui.element("div").classes(
                    f"h-full rounded-full {_BREADTH_FILL[B.breadth_is_thin(share)]}"
                    f" w-[{width}%]")
            # The bar snaps to a whole percent; the label prints the share.
            ui.label(f"{float(share) * 100:.2f}%").classes(
                f"{_FAINT} text-[10px] tabular-nums w-12 text-right")

    def _mark_row(node, level, leaf):
        """One grid row. Returns its chevron, or None for a leaf."""
        chevron = None
        trend, excess = B.row_axes(node)
        quad = B.quadrant(trend, excess)
        with ui.element("div").classes(
                f"{GRID} {_ROW_H[level]} {_ROW_INDENT[level]} pr-6 border-b "
                f"{_ROW_EDGE} hover:bg-white/[0.02]"):
            with ui.row().classes("items-center no-wrap gap-2 min-w-0"):
                if leaf:
                    ui.element("div").classes("w-4 shrink-0")
                else:
                    chevron = ui.icon("chevron_right").classes(
                        f"{theme.MUTED} text-[16px] shrink-0")
                ui.label(str(node.get("label") or node.get("symbol") or "")) \
                    .classes(f"{_NAME_TXT[level]} leading-none truncate")
                ui.label(str(node.get("symbol") or "")).classes(
                    f"{_FAINT} text-[10px] tracking-[.08em] shrink-0")
            with ui.row().classes("items-center"):
                ui.label(B.quadrant_label(quad)).classes(
                    f"{_CHIP} {B.quadrant_class(quad)}")
            ui.label(as_percent(trend)).classes(f"{_NUM} {theme.LABEL} text-[12px]")
            ui.label(as_percent(excess)).classes(f"{_NUM} {theme.MUTED} text-[12px]")
            day = ui.label("").classes(f"{_NUM} text-[12px]")
            key = (level, node.get("symbol"))
            state["cells"].append((key, day))
            _set_day(day, key)
            _breadth(node)
        return chevron

    def _note(text, indent):
        ui.label(text).classes(
            f"{_FAINT} text-[10px] tracking-[.14em] uppercase "
            f"{indent} py-2.5 border-b {_ROW_EDGE}")

    # ── lazy expansion ──────────────────────────────────────────────────────
    # Children build INSIDE the expand handler, so the default screen is eleven
    # sector rows and the 376-row tree never exists at once. A body with children
    # was filled before — that is the cache — and every branch adds at least one
    # (a note where there is nothing else) so an empty branch cannot misread.
    def _panel(node, level):
        panel = ui.expansion(str(node.get("label") or "")).classes("w-full")
        with panel.add_slot("header"):
            chevron = _mark_row(node, level, leaf=False)
        with panel:
            body = ui.column().classes("w-full gap-0")
        return panel, chevron, body

    def _open(event, chevron, body, fill):
        chevron.set_name("expand_more" if event.value else "chevron_right")
        if event.value and not body.default_slot.children:
            with body:
                fill()

    def _sector_panel(node):
        panel, chevron, body = _panel(node, "sector")

        @guard
        def _expand_sector(event):
            _open(event, chevron, body, lambda: _fill_sector(node))
        panel.on_value_change(_expand_sector)

    def _fill_sector(node):
        industries = node.get("industries") or []
        orphans = node.get("orphan_stocks") or []
        for industry in industries:
            _industry_panel(industry)
        if orphans:
            # ``build_tree`` files a stock here when its industry was never
            # scored — 10 of 296 on 2026-08-19. Dropping them would quietly
            # shrink the sector.
            _note(ORPHANS, _ROW_INDENT["industry"])
            for stock in orphans:
                _mark_row(stock, "stock", leaf=True)
        if not industries and not orphans:
            _note(NO_INDUSTRIES, _ROW_INDENT["industry"])

    def _industry_panel(node):
        panel, chevron, body = _panel(node, "industry")

        @guard
        def _expand_industry(event):
            _open(event, chevron, body, lambda: _fill_industry(node))
        panel.on_value_change(_expand_industry)

    def _fill_industry(node):
        stocks = node.get("stocks") or []
        for stock in stocks:
            _mark_row(stock, "stock", leaf=True)
        if not stocks:
            # Real: 3 of 69 industries held no admitted member stock on
            # 2026-08-19, so an empty panel is a state, not a bug.
            _note(NO_STOCKS, _ROW_INDENT["stock"])

    # ── painting ────────────────────────────────────────────────────────────
    def _rebuild():
        state["cells"] = []
        rows_box.clear()
        dist_box.clear()
        levels = (state["payload"] or {}).get("levels") or {}
        # Counts come from the BUILT tree, so the headline is a fact about the
        # rows on screen — the design's claim for it — not about rows it dropped.
        sectors = B.build_tree(levels)
        line = headline_line(sectors)
        headline_lbl.text = line or WAITING
        headline_lbl.classes(remove=_HEADLINE_ALL, add=_HEADLINE[bool(line)])
        sub_lbl.set_visibility(bool(line))
        grid_wrap.set_visibility(bool(sectors))
        with dist_box:
            for quad, count in distribution(B.quadrant_counts(sectors)):
                with ui.row().classes(
                        f"{_CHIP} items-center gap-2 {B.quadrant_class(quad)}"):
                    ui.label(B.quadrant_label(quad))
                    ui.label(str(count)).classes("tabular-nums font-semibold")
        with rows_box:
            for node in sectors:
                _sector_panel(node)

    def _paint():
        state["refresh_until"] = None
        grid.busy.hide()
        scores, quotes = clocks(state["payload"])
        scores_lbl.text = scores
        quotes_lbl.text = quotes
        live = quotes != NO_QUOTES
        quotes_lbl.classes(remove=_QUOTES_ALL, add=_QUOTES_TXT[live])
        signature = scores_signature(state["payload"])
        if signature != state["sig"]:
            state["sig"] = signature
            _rebuild()
        for key, cell in state["cells"]:
            _set_day(cell, key)

    def _read():
        payload, version = bus_client.read_full(VIEW)
        state["payload"] = payload
        state["ver"] = version
        state["days"] = day_map((payload or {}).get("levels"))

    @guard
    def _request_refresh():
        if not _may_enqueue:
            return          # no button either — see shell.may_enqueue
        bus_client.request("sentiment", {"type": "refresh_bullbear"})
        # No toast: the region's spinner already says the page is waiting, and
        # the standard keeps a toast for the OUTCOME of an action.
        state["refresh_until"] = monotonic() + REFRESH_WAIT_SEC
        grid.busy.show()

    def _expire_refresh():
        """Lower the scrim once a Refresh can no longer be in flight.

        Without this the only thing that lowers it is a repaint, so a refresh
        that legitimately changes nothing leaves the scrim up for the whole
        ``busy.BUSY_TIMEOUT_SEC`` backstop — 30 s of "working" on the frozen tape
        that is exactly when a reader presses Refresh to ask why nothing moves.
        """
        until = state["refresh_until"]
        if until is not None and monotonic() >= until:
            state["refresh_until"] = None
            grid.busy.hide()
            # This one IS an outcome — the refresh completed and changed
            # nothing — so it survives as a toast where the "Refreshing…" one
            # did not. ``info``: nothing went wrong, and nothing needs acting on.
            kit.toast("info", NOTHING_CHANGED)

    @guard
    def _maybe_repaint():
        # The cheap ``:ver`` probe: an unchanged version costs one small GET and
        # no deserialize, per open tab, every 2 s.
        if bus_client.read_version(VIEW) == state["ver"]:
            _expire_refresh()
            return
        _read()
        _paint()

    _read()
    _paint()
    ui.timer(2.0, _maybe_repaint)
