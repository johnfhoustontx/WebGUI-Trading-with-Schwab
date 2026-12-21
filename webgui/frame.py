"""The app's frame: the left rail, the header and the group tab strip.

Both Tier-1 processes build with it -- the private app (``main._layout``) and
the public live screens (``live_main._render``) -- so a page wears ONE frame on
both origins (docs/plans/2026-12-04-one-site-design.md).

⚠ A SEAM, like ``shell.py``: it may never import ``main``, ``bus_client``,
``app_settings``, ``auth*``, ``login_page``, ``alerts`` or a page module, and
``tests/test_shell_seam.py`` pins its import list. What only the owner may see
(badges, dots, the status card, the System rows, the pin setting) reaches it
through ``OwnerHooks``; the public origin passes none, so none of it is built.
"""
import hashlib
import html
import json
import pathlib
from dataclasses import dataclass
from typing import Any, Callable, Sequence

from nicegui import ui

import market_hours
import page_help
import screen_names
import tours
from tours import tour_mark
from frame_geometry import (HEADER_PX, NAV_WIDTH_OPEN,  # noqa: F401 - main, the harness
                            NAV_WIDTH_RAIL)
from pages import fmt as _fmt
from pages import session_clock
from pages.options import theme
from pages.ui_guard import guard
from repo_paths import IS_DEV, SITE_HOST
from shared import market_calendar as _market_calendar
from shell import (_CRUMB_CONTEXT, _CRUMB_LEAF, _SUBTAB_SLOT, _breadcrumb_leaf,
                   brand_lockup_html, brand_mark_src, navigate_to, route_for)

# The logout route. A literal rather than ``login_page.LOGOUT_ROUTE``: that
# module imports the credential store, which this seam may never load.
# ``tests/test_frame.py`` pins the two equal.
LOGOUT_ROUTE = "/logout"

# Sections the PUBLIC frame never builds, whatever this origin publishes: the
# owner's account pages are absent for a visitor by rule, not because no
# route in them happens to be published today. ``SYSTEM_RAIL`` (System
# Status, Settings, Stop All Services, Sign out) and the data-feed card are
# the rail's foot, built only from ``OwnerHooks``.
PUBLIC_HIDDEN_SECTIONS = ("ACCOUNT",)


def _site_url() -> str:
    """The public site's Home, where the website's logo goes."""
    return f"https://{SITE_HOST}/"


@dataclass(frozen=True)
class OwnerHooks:
    """What only the owner's frame has, handed in by ``main._layout``.

    The frame draws rows, dots, badges and the pin control; the COUNTS behind
    them, the registries the 2-second watcher repaints from, the status card
    and the persisted pin all belong to the private app, and reach the frame
    through these callables so the frame never imports them."""
    badge_count: Callable[[str], int]                  # route -> alert count
    on_row_dots: Callable[[str, tuple], None]          # route, (rail, open) dots
    on_group_dots: Callable[[str, tuple, list], None]  # label, dots, child routes
    on_tab_badge: Callable[[str, Any], None]           # route, tab-strip badge
    status_card: Callable[[], None]                    # the rail foot's data-feed card
    pinned: Callable[[], bool]                         # is the rail pinned open
    on_pin: Callable[[Any], None]                      # the logo's click, given the drawer


def _row(route: str, icon: str) -> tuple:
    """A rail row: ``(route, label, icon)``, its label the screen's ONE name
    (``screen_names``, audit UI-01)."""
    return (route, screen_names.name(route), icon)


# Options is a menu GROUP; each child is a tab in the strip. Ordered by the
# trading workflow: find → analyze → track → repair. (route, label, icon)
OPTIONS_CHILDREN = [
    _row("/options/scanner", "radar"),
    # Strategy Finder is NOT here: it left this strip on 2026-09-13 for its own
    # main-menu row, directly under this group (see FLAT_NAV / NAV_SECTIONS).
    # The 30-45 DTE income window sits in the FIND phase beside the other two
    # scanners — it is the same find -> analyze -> track -> repair workflow at a
    # longer horizon, which is why it is a tab here and not a new rail group
    # (design doc 2026-09-05, "Menu placement").
    _row("/options/income", "savings"),
    # Expected Move left this strip on 2026-10-24 for Strategy Tools, where it
    # shares the Calculator's and the Simulator's position.
    _row("/options/captured", "bookmark"),
    _row("/options/paper", "request_quote"),
    _row("/options/portfolio", "account_balance_wallet"),
    # Shares sits in the TRACK phase beside the two paper screens: put
    # assignment turns an option position into stock, so the inventory is part
    # of what the book holds, not a separate workflow (design doc 2026-09-05).
    #
    # ⚠ This made NINE tabs in the Options strip (eight since Strategy Finder
    # moved to the main menu on 2026-09-13) — seven was the most it had
    # carried before Income and Shares landed together — and wrapping at a
    # narrow width is UNVERIFIED (nobody has opened a browser on it). The
    # design's stated fallback if it wraps is to move THIS page under ACCOUNT
    # beside /portfolio.
    _row("/options/shares", "inventory_2"),
    _row("/options/rescue", "healing"),
]

# Market context is a menu GROUP of the sentiment reads. NOTE ``_nav_group_link``
# navigates to children[0], so this group's RAIL item lands on /sentiment. The
# Market Dashboard (/market) was its first tab until 2026-12-05, when it became a
# rail row of its own under the Desk (FLAT_NAV). (route, label, icon)
SENTIMENT_CHILDREN = [
    _row("/sentiment", "insights"),
    _row("/sentiment/bullbear", "account_tree"),
    _row("/sentiment/sectors", "table_chart"),
    _row("/sentiment/rotation", "donut_large"),
    _row("/sentiment/rrg", "scatter_plot"),
    _row("/sentiment/momentum", "trending_up"),
]

# Standalone MAIN-MENU (rail) pages shown directly UNDER the Options group. Each
# is its own page with NO tab strip — deliberately NOT Options tab-strip entries.
# (route, label, icon)
OPTIONS_RAIL = [
    _row("/options/gamma", "stacked_line_chart"),
    # Net Premium & Flow (2026-12-05): Dealer Positioning's options-flow views
    # and Open Interest, on a page of their own directly under it.
    _row("/options/net-premium-flow", "waterfall_chart"),
    _row("/options/matrix", "grid_on"),
    _row("/options/flow", "bolt"),
    # Opening Scalp: the 08:36 CT call on $SPX / SPY / QQQ, with the measured
    # win rates of four 0DTE scalps. A morning read like Flow Alerts, so it sits
    # beside it - a rail page, not a tenth tab on the Options strip.
    _row("/options/scalp", "timer"),
]

# Market News became a GROUP on 2026-11-13. Headlines (/news: headlines, SEC
# filings and the economic calendar, from news_svc) keeps its route and stays
# first, so the rail item - which lands on children[0] - and every old bookmark
# still open it. X Feed (/news/x) is the watched X accounts (xfeed_svc). Both are
# market-wide reads, so the group sits under MARKETS where the page used to.
# (route, label, icon)
MARKET_NEWS_CHILDREN = [
    _row("/news", "newspaper"),
    _row("/news/x", "alternate_email"),
]

# The two MODELLING tools, paired as their own group (2026-07-28). They are the
# app's most tightly coupled pages — shared leg editor / strategy templates /
# page-state snapshot, plus a Copy-to-each-other button — but used to straddle two
# nav levels (Calculator a standalone rail page, Simulator an Options tab), so the
# copy button threw you between them. They are deliberately NOT Options tabs: that
# strip is the find → analyze → track → repair workflow over signals the app
# FINDS, whereas these two model legs you bring yourself.
#
# Expected Move joined them as the third tab on 2026-10-24: it draws the same
# position on an implied-volatility cone, and reads and writes the one position
# the three share (``pages/options/shared_position.py``). Its route keeps its
# old address, so every hand-off and bookmark still lands. (route, label, icon)
STRATEGY_TOOLS_CHILDREN = [
    _row("/options/calculator", "calculate"),
    _row("/options/simulator", "science"),
    _row("/options/expected-move", "candlestick_chart"),
]

# Trade Analyzer became a GROUP on 2026-08-22 (Phase 5): the single-symbol
# card and the ranked cross-section are the two halves of the same workflow —
# find a candidate, then research it — so they are peer tabs rather than one
# page hiding inside the other. (route, label, icon)
TRADE_CHILDREN = [
    _row("/trade", "query_stats"),
    _row("/trade/evidence", "fact_check"),
    _row("/trade/board", "leaderboard"),
    _row("/trade/plan", "assignment"),
]

# Flat top-level items (single-page apps). (route, label, icon)
FLAT_NAV = [
    _row("/desk", "space_dashboard"),
    # The macro tile board, out of Trend & Sentiment on 2026-12-05 (the owner's
    # ask) into the landing block, directly under the Desk.
    _row("/market", "dashboard"),
    # The Symbol Dossier: one screen per ticker. It joins the Desk in the
    # caption-less leading block (NAV_SECTIONS) — Desk answers "what is
    # happening", Symbol answers "tell me about X", and those are the two entry
    # points; everything else in the rail is a workflow step.
    _row("/symbol", "manage_search"),
    # Promoted out of the Options tab strip on 2026-09-13: it sits in the rail
    # directly under the Options group and above Trade Analyzer. It is a
    # one-symbol "which structure fits?" tool, used on its own rather than as a
    # step you tab into from the Scanner.
    _row("/options/swing", "swap_vert"),
    _row("/portfolio", "account_balance"),
    # How to Use This App (2026-12-20): the plain-English tour, alone under its
    # own HELP caption at the end of the menu.
    _row("/guide", "help_outline"),
]

# "More" is a menu GROUP for reports / documentation. Its tab strip is
# MORE_CHILDREN + SETTINGS_CHILDREN, so User Manuals renders as a flat PEER tab
# of EOD Report — the old indented sub-group is retired. (route, label, icon)
MORE_CHILDREN = [
    _row("/eod", "summarize"),
    _row("/blog", "article"),
    _row("/social", "share"),
    _row("/model-health", "monitor_heart"),
]

# Sub-menu items that used to nest under the Settings entry; Settings is now a
# standalone rail page (SYSTEM_RAIL), so this renders as a More tab. (route, label, icon)
SETTINGS_CHILDREN = [
    _row("/manuals", "menu_book"),
]

# Standalone MAIN-MENU (rail) pages pinned to the BOTTOM of the drawer (2026-08-12).
# These are the machine-level controls — health, configuration, shutdown — not part
# of any analysis workflow, so they were lifted out of the "More" tab strip and given
# their own block at the foot of the rail (the conventional place for them). Like
# OPTIONS_RAIL they are standalone: no tab strip, breadcrumb is just the page name.
# (route, label, icon)
#
# ``Sign out`` is the exception to "rail routes are shell pages": ``/logout`` is
# a raw ``@app.get`` that clears both cookies and 303s to the form. ``_nav_link``
# needs nothing special for it — the row is an ordinary in-place link, and the
# active wash is unreachable by construction, since ``active`` is always the
# route of a shell page being rendered and this route renders none.
SYSTEM_RAIL = [
    _row("/status", "monitor_heart"),
    _row("/settings", "settings"),
    _row("/terminate", "power_settings_new"),
    (LOGOUT_ROUTE, "Sign out", "logout"),
]

# The one DESTRUCTIVE item in the rail. It is rendered as a danger-outlined
# button rather than a plain navigation row (see ``_nav_danger_link``).
#
# It used to sit LAST, on the reasoning that nothing could then be overshot into
# it. That inverted on 2026-09-06, when the app went public and became something
# used from a phone: on a touch screen the bottom edge is the EASIEST thing to
# hit, so the last slot is the worst place for the irreversible control. Sign
# out took it instead — overshooting the stop now costs a re-login rather than
# the rest of the trading day. Settings still sits above the stop for the same
# reason it always did, and the stop itself now also demands a TOTP code
# (``pages/terminate.py``), so a mis-tap is two barriers from doing anything.
SYSTEM_DANGER_ROUTE = "/terminate"

# ── Main-menu groups (2026-07-11 nav redesign) ───────────────────────────────
# The drawer shows ONE flat item per group; the group's child pages render as a
# compact TAB STRIP across the top of the page (small padding), replacing the old
# expandable sub-menus. A group's drawer badge is the SUM of its children's badge
# counts; the per-page badges float on the tabs. (label, icon, children)
# Lookup order is irrelevant here (routes are unique, and both consumers below
# ITERATE) — the drawer decides where each group actually sits. Appended rather
# than inserted so the positional _NAV_GROUPS[0..2] reads in _layout stay valid.
_NAV_GROUPS = [
    ("Options", "candlestick_chart", OPTIONS_CHILDREN),
    ("Trend & Sentiment", "speed", SENTIMENT_CHILDREN),
    ("More", "more_horiz", MORE_CHILDREN + SETTINGS_CHILDREN),
    ("Strategy Tools", "build", STRATEGY_TOOLS_CHILDREN),
    ("Trade Analyzer", "query_stats", TRADE_CHILDREN),
    ("Market News", "newspaper", MARKET_NEWS_CHILDREN),
]


# ── Captioned rail sections (2026-08-16 nav redesign) ────────────────────────
# The drawer's reading order used to be implicit in the SEQUENCE of render calls
# inside ``_layout`` — the only way to reorder it was to edit render code. It is
# now data: three captioned sections, each a list of entries that are either a
# GROUP (rendered by ``_nav_group_link``, its children becoming the top tab
# strip) or a standalone RAIL PAGE (``_nav_link``).
#
# Entries reference their group/page BY NAME rather than restating it, so
# _NAV_GROUPS / OPTIONS_RAIL / FLAT_NAV stay the single source of each item's
# label + icon (which is also what the icon-distinctness test iterates). A typo
# raises at import — the module fails loudly instead of silently dropping a page
# out of the menu.
#
# Note the deliberate split: Dealer Positioning / Opportunity Board / Flow Alerts
# sit under MARKETS as market-WIDE reads, while the Options group under STRATEGY
# is the per-signal find → analyze → track → repair workflow.
def _sec_group(label: str):
    """NAV_SECTIONS entry for the ``_NAV_GROUPS`` group called ``label``."""
    for lbl, icon, children in _NAV_GROUPS:
        if lbl == label:
            return ("group", lbl, icon, children)
    raise KeyError(f"no nav group named {label!r}")


def _sec_page(route: str):
    """NAV_SECTIONS entry for the standalone rail page at ``route``."""
    for path, label, icon in OPTIONS_RAIL + FLAT_NAV:
        if path == route:
            return ("page", path, label, icon)
    raise KeyError(f"no rail page at {route!r}")


# (caption, entries). The caption's COUNT is derived from len(entries) at render
# time — never written down, so it cannot go stale when a page is added.
#
# A caption of None means "render NO header at all" — not an empty one. The Desk
# (the landing page), the Market Dashboard and the Symbol Dossier are pinned
# above every caption: the rail's mirror of the bottom-pinned SYSTEM_RAIL block,
# marking the ENTRY POINTS — "what is happening", "what is the market doing" and
# "tell me about X" — rather than filing any of them under one of the three
# workflow sections. Their breadcrumbs are likewise a bare ["Desk"] /
# ["Market Dashboard"] / ["Symbol"], since there is no section to name above them.
NAV_SECTIONS = [
    (None, [_sec_page("/desk"), _sec_page("/market"), _sec_page("/symbol")]),
    ("MARKETS", [
        _sec_page("/options/gamma"),      # Dealer Positioning
        _sec_page("/options/net-premium-flow"),   # Net Prem | Flow | Open Interest
        _sec_page("/options/matrix"),     # Opportunity Board
        _sec_page("/options/flow"),       # Flow Alerts
        _sec_group("Market News"),        # Headlines | X Feed
        _sec_group("Trend & Sentiment"),
    ]),
    ("STRATEGY", [
        _sec_group("Strategy Tools"),
        _sec_group("Options"),
        _sec_page("/options/scalp"),      # Opening Scalp
        _sec_page("/options/swing"),      # Strategy Finder
        _sec_group("Trade Analyzer"),
    ]),
    ("ACCOUNT", [
        _sec_page("/portfolio"),
        _sec_group("More"),
    ]),
    ("HELP", [_sec_page("/guide")]),
]


def _group_children(active: str):
    """The child list of the group containing ``active``, or None (flat page)."""
    for _label, _icon, children in _NAV_GROUPS:
        if any(path == active for path, _l, _i in children):
            return children
    return None


# ── Deep Slate shell helpers (Phase 2) — pure, unit-tested in test_shell.py ──
# The section the SYSTEM_RAIL pages belong to. They sit in their own bottom-pinned
# block rather than under a NAV_SECTIONS caption, so the breadcrumb names it here —
# leaving them section-less would reintroduce the very inconsistency the trail
# below exists to remove.
SYSTEM_SECTION = "System"


def breadcrumb_trail(active: str):
    """The header breadcrumb as a LIST of labels, root first.

    Every page reads the same way — the path you would take through the menu to
    reach it::

        Markets   ›  Dealer Positioning              (a standalone rail page)
        Markets   ›  Trend & Sentiment  ›  RRG       (a page inside a group)
        Strategy  ›  Options  ›  Market Scanner
        System    ›  Settings                        (the footer block)

    Until 2026-08-16 a rail page rendered as its own name with NO parent while a
    grouped page rendered "Group › Page", so the first crumb meant a different
    thing depending on where you happened to be — "Dealer Positioning" and
    "Options" occupied the same slot despite being a page and a group. Captioned
    sections make one scheme possible for every item.

    Captions are stored upper-case for the rail's mono type; the header wants
    them as words, hence ``.title()``. Empty labels are dropped so a route
    missing from ``_NAV_LABEL`` degrades to its section rather than rendering a
    trailing separator with nothing after it.
    """
    for caption, entries in NAV_SECTIONS:
        # A None caption is the pinned landing block (see NAV_SECTIONS): it has no
        # section name, so its pages render as a bare leaf rather than growing an
        # empty leading crumb and a stray separator.
        head = caption.title() if caption else ""
        for entry in entries:
            if entry[0] == "group":
                _kind, label, _icon, children = entry
                if any(path == active for path, _l, _i in children):
                    return [c for c in (head, label,
                                        _NAV_LABEL.get(active, "")) if c]
            elif entry[1] == active:
                return [c for c in (head, entry[2]) if c]
    for path, label, _icon in SYSTEM_RAIL:
        if path == active:
            return [SYSTEM_SECTION, label]
    return [_NAV_LABEL.get(active, theme.BRAND_NAME)]


# `brand_mark_src` / `brand_lockup_html` moved to shell.py on 2026-09-09 and are
# re-exported at the top of this file -- the public live screens draw the same
# lockup in their own header and may never import this module.


def nav_pin_tooltip():
    """Hover text for the logo, which is the menu's pin control.

    States BOTH directions rather than the current one. The tooltip is built once
    per page render while ``_toggle_pin`` changes the state without rebuilding, so
    a state-aware string ("Unpin the menu") would be wrong the moment you used it
    — and storing a ref to correct it would reintroduce the cross-tab sharing bug
    the breadcrumb leaf just had. The old wording, "Pin / unpin the menu", named
    the control rather than the outcome and left you to work out which half
    applied to the state you were in."""
    return "Pin the menu open, or unpin it back to the icon rail"


def window_title(page: str | None = None):
    """The browser-tab / taskbar title, environment-tagged.

    Prefixed in dev so a tab is identifiable before it renders (and in the
    taskbar, where the favicon is per-route and the title is the only tell).
    Prod is EXACTLY the unprefixed title — unchanged from before environments.

    ``page`` is the per-page label. It is a parameter because ``_layout`` calls
    ``ui.page_title`` on EVERY page, and that OVERRIDES the ``ui.run(title=…)``
    default — so tagging only the ``ui.run`` title left every real page reading
    e.g. "Market Scanner" in both environments, which is precisely where the
    distinction is needed: the chip is in the page, but the tab strip is what
    you read when the tabs are narrow. Verified in a live browser, not inferred.
    """
    base = page or theme.BRAND_NAME
    return f"DEV · {base}" if IS_DEV else base


def market_status_parts(now=None):
    """("MARKET OPEN"|"MARKET CLOSED", is_open) for the header pill.

    Uses the shared trading-day + 08:00–15:00 CT gate (``market_hours.in_market_hours``)."""
    from datetime import datetime
    try:
        n = now if now is not None else datetime.now(market_hours.CT)
        return ("MARKET OPEN", True) if market_hours.in_market_hours(n) else ("MARKET CLOSED", False)
    except Exception:  # noqa: BLE001 — chrome must never break a page render.
        return "MARKET CLOSED", False


# The pill's words and its FIXED colour class per phase of the day (the classes
# are in _NAV_CSS). Overnight, pre-market and post-market share the amber one.
_PILL_BY_PHASE = {
    "overnight": ("OVERNIGHT", "mkt-extended"),
    "premarket": ("PRE-MARKET", "mkt-extended"),
    "regular": ("MARKET OPEN", "mkt-open"),
    "postmarket": ("POST-MARKET", "mkt-extended"),
    "closed": ("MARKET CLOSED", "mkt-closed"),
}
# How often an open page re-reads the phase, seconds. The pill changes five
# times a day, so this is only how late a page left open may be.
_PILL_REFRESH_SEC = 15.0


def market_pill_parts(now=None):
    """``(label, css_class)`` for the header pill.

    From ``[day_phases] from`` in ``config/sessions.toml`` (2026-12-06) the pill
    names the phase of the stock market's day, decided by
    ``market_calendar.day_phase``. Before that date it is the two-state pill of
    ``market_status_parts``, unchanged."""
    from datetime import datetime
    try:
        n = now if now is not None else datetime.now(market_hours.CT)
        if _market_calendar.day_phases_active(n.astimezone(market_hours.CT).date()):
            return _PILL_BY_PHASE[_market_calendar.day_phase(n).value]
        label, is_open = market_status_parts(n)
        return label, ("mkt-open" if is_open else "mkt-closed")
    except Exception:  # noqa: BLE001 — chrome must never break a page render.
        return _PILL_BY_PHASE["closed"]


# What the pill calls the phase that starts next, ahead of its time. The phase
# after Post-market is Market closed, which reads better as the end of the
# current one. Market open never shows: the countdown already counts to it.
_PILL_NEXT_WORD = {
    "overnight": "OVERNIGHT",
    "premarket": "PRE-MARKET",
    "regular": "OPEN",
    "postmarket": "POST-MARKET",
    "closed": "ENDS",
}
# Two instants this close are the same time on a clock that shows minutes.
_SAME_INSTANT_SEC = 60.0


def market_pill_next(now=None):
    """``"OVERNIGHT 20:00"``, ``"ENDS 19:00"``, ``"OVERNIGHT SUN 20:00"`` or ``""``:
    the phase that starts next and when, Central, for the pill's second word.

    The countdown beside the pill (``pages.session_clock``) already counts to
    the regular open and to the day's close, so the pill names the next start
    only when it is a DIFFERENT instant: never in pre-market (next is the open)
    or the regular session (next is the close), always overnight, post-market
    and closed. The weekday joins the time once it is more than
    ``[day_phases] weekday_after_h`` hours away and not today. Off with
    ``[day_phases] show_next``, and empty before the phases begin."""
    from datetime import datetime, timedelta
    try:
        if not _market_calendar.day_phase_next_shown():
            return ""
        n = now if now is not None else datetime.now(market_hours.CT)
        n = n.astimezone(market_hours.CT)
        if not _market_calendar.day_phases_active(n.date()):
            return ""
        nxt = _market_calendar.next_day_phase(n)
        if nxt is None:
            return ""
        phase, at = nxt
        at = at.astimezone(market_hours.CT)
        counted = n + timedelta(seconds=session_clock.countdown_target(n)["left"])
        if abs((at - counted).total_seconds()) < _SAME_INSTANT_SEC:
            return ""
        when = _fmt.clock(at)
        far = (at - n).total_seconds() / 3600.0
        if at.date() != n.date() and far > _market_calendar.day_phase_weekday_after_h():
            when = f"{_fmt.weekday(at).upper()} {when}"
        return f"{_PILL_NEXT_WORD[phase.value]} {when}"
    except Exception:  # noqa: BLE001 — chrome must never break a page render.
        return ""


def mount_market_pill():
    """Draw the header pill and keep it current: a page left open across the
    open, the close or 19:00 changes its word and colour without a reload.
    Returns ``(pill, label, next_label)``; the next label is hidden when
    ``market_pill_next`` has nothing to add."""
    label, cls = market_pill_parts()
    nxt_text = market_pill_next()
    with ui.row().classes(f"mkt-pill {cls} no-wrap") as pill:
        ui.element("div").classes("dot")
        text = ui.label(label).classes(
            "lbl text-[12px] font-medium tracking-[.03em]")
        nxt = ui.label(nxt_text).classes(
            "lbl ns-phone-hide text-[12px] font-medium tracking-[.03em] "
            "opacity-75 pl-[7px] border-l border-current")
        nxt.set_visibility(bool(nxt_text))
    shown = {"label": label, "cls": cls, "next": nxt_text}

    @guard
    def _tick():
        new_label, new_cls = market_pill_parts()
        if new_cls != shown["cls"]:
            pill.classes(remove=shown["cls"], add=new_cls)
            shown["cls"] = new_cls
        if new_label != shown["label"]:
            text.text = new_label
            shown["label"] = new_label
        new_next = market_pill_next()
        if new_next != shown["next"]:
            nxt.text = new_next
            nxt.set_visibility(bool(new_next))
            shown["next"] = new_next

    ui.timer(_PILL_REFRESH_SEC, _tick)
    return pill, text, nxt


# ── Nav rail geometry ───────────────────────────────────────────────────────
# NAV_WIDTH_RAIL, NAV_WIDTH_OPEN and HEADER_PX live in ``frame_geometry.py``
# (imported above), a module that imports nothing, so a reader can take them
# without loading NiceGUI. Their meaning is documented there.


def drawer_width(pinned: bool) -> int:
    """Quasar ``width`` prop for the nav drawer: the full menu when pinned, else
    the icon rail (hover widens it via CSS only — the layout offset stays here)."""
    return NAV_WIDTH_OPEN if pinned else NAV_WIDTH_RAIL


_NAV_LABEL = {route: label for route, label, _icon in
              OPTIONS_CHILDREN + OPTIONS_RAIL + STRATEGY_TOOLS_CHILDREN
              + SENTIMENT_CHILDREN + TRADE_CHILDREN + FLAT_NAV
              + MORE_CHILDREN + SETTINGS_CHILDREN + SYSTEM_RAIL
              + MARKET_NEWS_CHILDREN}


# Quasar-internal styling — only the rules component .classes() can't reach live
# here (nav-link/icon/badge/title visuals moved to Tailwind utilities in Phase 1).
# The drawer is a FLAT main menu (2026-07-11) — each group's child pages render as
# the .compact-tabs strip across the top of the page instead of expandable
# sub-menus, so the old expansion rules are gone.
_NAV_CSS = """
.nav-drawer { gap: 2px; }
/* Active nav item pill — the "Deep Slate" look: a SUBTLE navy tint (not a solid
   accent fill), paired with the item's own icon, which carries the active state
   (see the .nav-active .nav-icon accent below). The rgba here is the STOCK look;
   when [menu].accent is set, theme.build_nav_css re-emits this wash, the
   .compact-tabs fill and the icon accent in that colour (injected after this
   block, so it wins) — since 2026-09-19. */
.nav-drawer .nav-active { background: rgba(107,134,255,0.13); }
.nav-drawer .nav-active .nav-label { color: #eef1f6; font-weight: 600; }
.nav-drawer .q-item { border-radius: 10px; }
/* ── Icon rail (2026-07-15) ────────────────────────────────────────────────
   THE DOM SPLIT — the trap that cost hours; do not re-learn it. `.nav-drawer` is
   NOT the <aside>. NiceGUI puts the drawer's classes on Quasar's inner content
   div, so the tree is:
       <aside class="q-drawer" style="width:64px">   ← the WIDTH lives here
         <div class="q-drawer__content fit scroll nicegui-drawer nav-drawer">
   The width must therefore be widened on the ASIDE, reached from our class via
   :has(). A rule on `.nav-drawer` itself targets a CHILD of the element holding
   the width and can never win.
   Why !important: Quasar writes the width as an INLINE style, and only an author
   !important declaration beats an inline one. It works here because the aside
   carries no LAYERED !important rule. Note the asymmetry: an unlayered
   !important does NOT beat NiceGUI's layer(quasar_importants) rules — e.g.
   `.fit{width:100%!important}` — but .fit is on the CONTENT div, and 100% of a
   248px aside is what we want anyway.
   Quasar's LAYOUT still uses the rail width, so .q-page-container's padding never
   changes — the expanded menu OVERLAYS the content instead of reflowing it (this
   app's Highcharts have no ResizeObserver, so a reflow on every hover would leave
   charts mis-sized). :focus-within expands for keyboard users, who otherwise get
   a rail of unreadable opacity:0 labels. .nav-pinned opts out: the drawer is
   already laid out at the open width.
   The width prop + the .nav-pinned class are wired in _layout/_toggle_pin.
   The open width is interpolated from NAV_WIDTH_OPEN — see the f-string
   appended after this block. */
.q-drawer:has(> .nav-drawer:not(.nav-pinned)) { transition: width .18s ease; }
/* .nav-drawer IS the real scroller (Quasar's .scroll sets overflow:auto), so the
   clip belongs here: it stops the 248px of content from raising a horizontal
   scrollbar in the 64px rail. It cannot clip the corner count badges — they sit
   ~40px from the drawer's left edge, well inside the rail. */
.nav-drawer { overflow-x: hidden; }
/* A thin scrollbar, because the rail cannot spare a default one. .nav-drawer IS
   the scroller, and once the menu is taller than the window (measured: 637px of
   content against 579px at a 720px-tall window — a laptop, not a contrived case)
   a stock ~15px scrollbar takes a fifth of the 68px rail, squeezing every row and
   the status card down to 24px. flex-nowrap makes that scroll happen instead of
   wrapping, so this is the other half of that fix. */
.nav-drawer { scrollbar-width: thin; scrollbar-color: rgba(255,255,255,.16) transparent; }
.nav-drawer::-webkit-scrollbar { width: 6px; }
.nav-drawer::-webkit-scrollbar-track { background: transparent; }
.nav-drawer::-webkit-scrollbar-thumb {
    background: rgba(255,255,255,.16); border-radius: 3px; }
/* Labels + the group title clip (not wrap) in the rail and fade in as it opens.
   Only the rail's fade lives here: it keys off an ANCESTOR's hover/focus/pinned
   state, which no Tailwind utility can express (the rest of the nav's typography
   is in .classes()). */
.nav-drawer .nav-label { white-space: nowrap; }
.nav-drawer .nav-title, .nav-drawer .nav-label {
    opacity: 0; transition: opacity .14s ease; }
.nav-drawer.nav-pinned .nav-title, .nav-drawer.nav-pinned .nav-label,
.nav-drawer:hover .nav-title, .nav-drawer:hover .nav-label,
.nav-drawer:focus-within .nav-title, .nav-drawer:focus-within .nav-label {
    opacity: 1; }
/* Section captions (MARKETS / STRATEGY / ACCOUNT) are unreadable in a 68px rail,
   so the collapsed state shows a hairline where the caption would be. .nav-sep is
   the exact INVERSE of the .nav-title rule above — visible by default, faded out
   under the same three "drawer is open" selectors. Both live inside one
   fixed-height, position:relative header box (see _nav_section_header), so this
   is a cross-fade in place: neither state reflows the rail. */
.nav-drawer .nav-sep { opacity: 1; transition: opacity .14s ease; }
.nav-drawer.nav-pinned .nav-sep,
.nav-drawer:hover .nav-sep,
.nav-drawer:focus-within .nav-sep { opacity: 0; }
/* ── Notification dots ─────────────────────────────────────────────────────
   A drawer row shows a plain red dot, never a number: at 68px a count is
   unreadable and it sat ON the icon. Each row mounts TWO dots and this swaps
   them, because their POSITION has to change with the drawer state and a single
   element cannot be both. Collapsed → the corner of the icon, the only thing
   visible. Open → the right end of the row, clear of the label (an ml-auto dot
   in the rail would sit at x~250, i.e. clipped out of sight).
   Both are hidden unless the row carries .nav-alert-on, which _alert_dot adds —
   deliberately NOT set_visibility, whose single-class .hidden these rules would
   out-specify, showing a dot on every row the moment the drawer opened.
   The open-state rules need the extra pseudo-class to beat the 3-class rail rule
   above them; that is why they repeat .nav-alert-on rather than relaxing it. */
.nav-drawer .nav-alert-rail, .nav-drawer .nav-alert-open { display: none; }
.nav-drawer .nav-alert-rail.nav-alert-on { display: block; }
.nav-drawer.nav-pinned .nav-alert-rail.nav-alert-on,
.nav-drawer:hover .nav-alert-rail.nav-alert-on,
.nav-drawer:focus-within .nav-alert-rail.nav-alert-on { display: none; }
.nav-drawer.nav-pinned .nav-alert-open.nav-alert-on,
.nav-drawer:hover .nav-alert-open.nav-alert-on,
.nav-drawer:focus-within .nav-alert-open.nav-alert-on { display: block; }
/* Footer service-status card. The CARD stays in both states — the feed's health
   is the one thing in the footer you want visible without opening anything — but
   at 68px only its DOT fits, so the text column and the count are dropped and the
   dot sits on the shared icon column. display, not opacity, so the hidden parts
   surrender their width instead of pushing the dot out of the rail.
   The count needs the same .nav-status-count-on gate the alert dots use: NiceGUI's
   set_visibility toggles the single-class .hidden, which these two-class state
   rules would out-specify, so a zero count would reappear the moment the drawer
   opened.
   @keyframes is the one thing no Tailwind utility expresses, so it belongs in
   this Quasar-internal block rather than being a new exception. */
.nav-drawer .nav-status-text, .nav-drawer .nav-status-count { display: none; }
.nav-drawer.nav-pinned .nav-status-text,
.nav-drawer:hover .nav-status-text,
.nav-drawer:focus-within .nav-status-text { display: flex; }
.nav-drawer.nav-pinned .nav-status-count.nav-status-count-on,
.nav-drawer:hover .nav-status-count.nav-status-count-on,
.nav-drawer:focus-within .nav-status-count.nav-status-count-on { display: block; }
@keyframes ns-pulse {
    0%, 100% { opacity: 1; transform: scale(1); }
    50% { opacity: .35; transform: scale(.82); }
}
.nav-status-dot { animation: ns-pulse 2.4s ease-in-out infinite; }
.nav-status-live { background: #3ddc97; box-shadow: 0 0 0 3px rgba(61,220,151,.15); }
.nav-status-warn { background: #f5a524; box-shadow: 0 0 0 3px rgba(245,165,36,.15); }
/* Unknown = the probe or the bus failed. Deliberately NOT animated: a pulse says
   "live", and a card that cannot measure anything must not claim to be. */
.nav-status-unknown { background: #6b7898; animation: none; }
/* Active icon accent. MUST be !important AND 3 classes: theme.build_nav_css
   emits `.nav-drawer .q-icon{color:<[menu].text>!important}` (2 classes) and is
   injected AFTER this block, so equal-specificity would lose. */
.nav-drawer .nav-active .nav-icon { color: #6b86ff !important; }
/* Same specificity argument for the danger button, and it applies to its LABEL as
   well as its icon — measured in a live browser, where the label rendered
   #98a1c0: build_nav_css's `.nav-drawer a{color:<[menu].text>!important}` paints
   the <a>, and a label with no colour of its own simply inherits it. A Tailwind
   text-[#ff8f92] on the link cannot win against an !important. */
.nav-drawer .nav-danger .nav-icon,
.nav-drawer .nav-danger .nav-label { color: #ff8f92 !important; }
/* Compact tab strip (the sub-menu tabs under the header): Deep Slate PILL tabs in
   a raised rounded container — no folder baseline. The active pill is a soft navy
   tint; inactive are plain. Quasar-internal (q-tab). */
.compact-tabs {
  background: #111731; border-radius: 12px; padding: 4px 5px; min-height: 0;
}
.compact-tabs .q-tab {
  min-height: 30px; padding: 0 13px; margin-right: 2px;
  border-radius: 8px; background: transparent; color: #8891ab;
}
.compact-tabs .q-tab--active {
  background: rgba(107,134,255,0.16); color: #dbe2ff;
}
.compact-tabs .q-tab__indicator { display: none; }
.compact-tabs .q-tab__label { font-size: 13px; font-weight: 500; }
/* The subtab-row rules (.compact-subtabs) moved to shell.SUBTAB_CSS on
   2026-09-07: a page mounts that row itself, so the PUBLIC entrypoint needs the
   rules too and cannot import this module. Still injected here by _layout. */
/* Flush tab panels — Quasar gives each q-tab-panel 16px padding; pages whose
   panels should hug their card/table edges opt in with .flush-panels. */
.flush-panels .q-tab-panel { padding: 4px 0 0 0; }
/* Page-help tooltips — mounted on every nav TAB + drawer item (the header "?"
   fab was removed 2026-07-12); shown after the mouse rests 2 s (q-tooltip delay). */
.q-tooltip.help-tip { background: #1e2735; color: #e7edf5; font-size: .82rem;
    line-height: 1.5; padding: 12px 16px; border: 1px solid rgba(255,255,255,.14);
    border-radius: 10px; box-shadow: 0 8px 28px rgba(0,0,0,.45); }
.q-tooltip.help-tip strong { color: #fff; }
.q-tooltip.help-tip p { margin: .4em 0; }
.q-tooltip.help-tip ul { padding-left: 1.15em; margin: .35em 0; }
.q-tooltip.help-tip li { margin: .2em 0; }
/* ── Deep Slate shell chrome (Phase 2) ─────────────────────────────────────
   Market-status pill. rgba lives in raw CSS (not Tailwind classes) so the
   bundled JIT never has to emit rgba arbitraries. The header brand lockup
   (logo mark + two-tone wordmark) is themed separately in theme.BRAND_CSS,
   built from the [brand] config block. */
.mkt-pill { display: flex; align-items: center; gap: 7px; height: 28px;
  padding: 0 11px; border-radius: 8px; }
.mkt-pill .dot { width: 7px; height: 7px; border-radius: 50%; flex: none; }
.mkt-open { background: rgba(53,194,129,0.12); border: 1px solid rgba(53,194,129,0.28); }
.mkt-open .dot { background: #35c281; box-shadow: 0 0 8px rgba(53,194,129,0.8); }
.mkt-open .lbl { color: #5fd6a2; }
.mkt-closed { background: rgba(255,255,255,0.05); border: 1px solid rgba(255,255,255,0.09); }
.mkt-closed .dot { background: #7a84ad; }
.mkt-closed .lbl { color: #8891ab; }
/* Overnight, pre-market and post-market: trading, but not the regular session. */
.mkt-extended { background: rgba(245,181,66,0.12); border: 1px solid rgba(245,181,66,0.30); }
.mkt-extended .dot { background: #f5b542; box-shadow: 0 0 8px rgba(245,181,66,0.7); }
.mkt-extended .lbl { color: #f7c869; }
/* Header brand mark — theme.build_brand_css sizes it; this adds the design's
   hairline so the logo doesn't float on the bar. */
.brand-mark { border: 1px solid rgba(255,255,255,.1); }
/* The logo IS the menu's pin control (2026-08-16), so it is a q-btn — which
   arrives with its own padding and min-height and would otherwise inflate the
   bar. Stripping those lets the image alone define the button's box.
   The header's own vertical padding is halved at the same time: the bar measured
   60px = 16px padding x2 + 28px of content, so the padding is exactly what was
   capping the logo. 8 + 44 + 8 is the same 60px with a 44px mark — the largest
   that fits while keeping real clearance and not moving the bar by a pixel. */
.q-header { padding-top: 8px; padding-bottom: 8px; }
.brand-mark-btn.q-btn {
  padding: 0; min-height: 0; min-width: 0; border-radius: 12px;
}
.brand-mark-btn .q-btn__content { padding: 0; }
.brand-mark-btn:hover .brand-mark { border-color: rgba(255,255,255,.28); }
"""

# The rail's open width is the ONE CSS value that must equal a Python constant —
# Quasar lays the drawer out at the RAIL width and only this rule widens the
# aside on hover, so a drift between the two would leave the expanded menu
# clipped. Appended as its own f-string because the block above is a plain
# literal (interpolating it would mean escaping every CSS brace in the file).
_NAV_CSS += f"""
.q-drawer:has(> .nav-drawer:not(.nav-pinned)):hover,
.q-drawer:has(> .nav-drawer:not(.nav-pinned)):focus-within {{
    width: {NAV_WIDTH_OPEN}px !important; box-shadow: 0 12px 40px rgba(0,0,0,.5); }}
"""

# The header's height, FIXED at HEADER_PX (it measured 60px before it was fixed:
# 8px padding + the 44px logo + 8px), so the page below it starts at a known
# offset on both origins.
_NAV_CSS += f"""
.q-header {{ height: {HEADER_PX}px; }}
"""

# The active group tab glows (theme.tab_glow_css). [menu] re-colours and resizes
# it through theme.build_nav_css, injected after this block.
_NAV_CSS += theme.tab_glow_css(".compact-tabs")

# THE PHONE LAYOUT, both origins ([frame] phone_width, theme.FRAME_PHONE_PX).
# Below the width Quasar makes the drawer an overlay (``behavior=default`` with
# that ``breakpoint``), closed until the logo (app) or the menu button (website)
# opens it. ONE source decides "phone": Quasar's own mobile mode, the
# ``q-drawer--mobile`` class it sets when the layout is at or under the
# breakpoint. A width media query beside it disagreed at the edge (Quasar's
# test is inclusive and counts the scrollbar), and at exactly 960px the drawer
# was a closed overlay while the CSS hid the menu button: no menu on either
# origin. So every rule here keys on that class, and so does the logo
# (``_MOBILE_JS``).
#
# The slide-out is the OPEN menu, 264px with its labels: the same "drawer is
# open" rules the pinned rail uses. Its width is set HERE rather than on the
# drawer's width prop, and so is its closed position, because Quasar hides a
# closed overlay by translating it left by the prop's width (68): a prop
# changed to 264 for the phone would outlive the phone, and a tablet turned to
# landscape got a 264px rail with faded labels. ``q-layout--prevent-focus`` is
# Quasar's own "closed" class. These rules come LAST so each wins over its
# equally specific rail rule above. The header drops what does not fit
# (.ns-phone-hide: the wordmark, the context crumbs, the session clock) and
# keeps the leaf crumb and the market pill; .ns-phone-only is the website's
# menu button, drawn only while the drawer is in mobile mode.
_NAV_CSS += f"""
.ns-phone-only {{ display: none !important; }}
body:has(.q-drawer--mobile) .ns-phone-only {{ display: inline-flex !important; }}
body:has(.q-drawer--mobile) .ns-phone-hide {{ display: none !important; }}
.q-drawer.q-drawer--mobile {{ width: {NAV_WIDTH_OPEN}px !important; }}
.q-drawer.q-drawer--mobile.q-layout--prevent-focus {{
    transform: translateX(-{NAV_WIDTH_OPEN}px) !important; }}
.q-drawer--mobile > .nav-drawer .nav-title,
.q-drawer--mobile > .nav-drawer .nav-label {{ opacity: 1; }}
.q-drawer--mobile > .nav-drawer .nav-sep {{ opacity: 0; }}
.q-drawer--mobile > .nav-drawer .nav-alert-rail.nav-alert-on {{ display: none; }}
.q-drawer--mobile > .nav-drawer .nav-alert-open.nav-alert-on {{ display: block; }}
.q-drawer--mobile > .nav-drawer .nav-status-text {{ display: flex; }}
.q-drawer--mobile > .nav-drawer .nav-status-count.nav-status-count-on {{ display: block; }}
"""

# The logo's click carries the browser's answer to "is the drawer in Quasar's
# mobile mode?", so the server decides with no round trip. (It once asked
# ``ui.run_javascript`` after the tap, which times out after a second: on a
# slow phone the tap fell through to the PIN and saved the flipped pin to the
# owner's settings, opening nothing.)
_MOBILE_JS = "() => emit(!!document.querySelector('.q-drawer--mobile'))"


def _help_tooltip(path: str) -> None:
    """Page-help tooltip mounted inside the CURRENT element (a nav tab / drawer
    item): the plain-language guide for ``path`` (page_help), shown after the
    mouse RESTS on the element for 2 s (q-tooltip ``delay``). Replaced the old
    header "?" fab (2026-07-12) — the help now lives on the menu items themselves."""
    with ui.tooltip().props("delay=2000 max-width=480px").classes("help-tip"):
        ui.markdown(page_help.help_md(path)).classes("text-left")


def _count_badge(n: int) -> ui.badge:
    """A count badge (the theme's negative red) floating on its parent's top-right corner, hidden at 0.

    Since 2026-08-16 this serves the TAB STRIP only — the drawer shows a plain dot
    instead (``_alert_dot``), so the exact number lives on the tabs, which is
    where you go to act on it. The 2s watcher keeps it current via ``_set_badge``.
    ``floating`` is position:absolute, so the parent must be POSITIONED; the
    tab-strip call site relies on Quasar's ``.q-tab`` already being relative."""
    badge = ui.badge(str(n) if n else "").props("color=negative rounded floating")
    badge.set_visibility(bool(n))
    return badge


def _set_badge(badge: ui.badge, n: int) -> None:
    """Point a mounted count badge at ``n`` — the update half of ``_count_badge``
    (0 blanks the text AND hides it, so an empty badge never renders as a dot)."""
    badge.text = str(n) if n else ""
    badge.set_visibility(bool(n))


def _alert_dot(count: int, *, rail: bool):
    """One of a nav row's two red notification dots — corner (rail) or right (open).

    Visibility is a CLASS (``nav-alert-on``), not ``set_visibility``. NiceGUI's
    set_visibility toggles Tailwind's single-class ``.hidden{display:none}``,
    which the two-class state rules in ``_NAV_CSS`` would out-specify — a row with
    zero alerts would show its dot the moment the drawer opened. Making "has
    alerts" a class the state rules require instead means the two facts compose
    rather than fight.
    """
    where = ("nav-alert-rail absolute top-0 right-0" if rail
             else "nav-alert-open ml-2")
    dot = ui.element("div").classes(
        f"{where} w-[7px] h-[7px] rounded-full bg-[#e5484d] flex-none")
    if count:
        dot.classes(add="nav-alert-on")
    return dot


def _set_alert(dots, n: int) -> None:
    """Point a row's dot pair at ``n`` — the update half of ``_alert_dot``."""
    for dot in dots:
        if n:
            dot.classes(add="nav-alert-on")
        else:
            dot.classes(remove="nav-alert-on")


def _nav_icon(icon: str, count: int, dot: bool = True):
    """The rail's icon plus its COLLAPSED-state notification dot.

    The icon is the ONLY thing visible when the rail is collapsed, so it carries
    the active state, and the corner dot rides it there. Once the drawer opens the
    dot moves out to the right of the row (``_alert_dot(rail=False)``) so it stops
    sitting on top of the icon — the two swap by CSS, see _NAV_CSS.

    Takes no is_active: the accent is painted by _NAV_CSS's
    `.nav-drawer .nav-active .nav-icon`, keyed off the LINK's .nav-active, which
    the caller already sets. It has to be keyed there — it needs 3 classes to
    out-specify theme.build_nav_css's `.nav-drawer .q-icon{...!important}`
    ([menu].text), injected after _NAV_CSS, so a 2-class marker on the icon
    itself would tie and lose."""
    # ``relative`` is load-bearing, not layout garnish: the corner dot is
    # position:absolute, so it anchors to the nearest POSITIONED ancestor. Drop
    # this and it escapes up the tree instead of sitting on the icon corner.
    with ui.element("div").classes(
            "relative flex items-center justify-center flex-none w-6 h-6"):
        ui.icon(icon).classes("nav-icon text-[20px]")
        made = _alert_dot(count, rail=True) if dot else None
    return made


def _nav_link(path: str, label: str, icon: str, active: str,
              owner: "OwnerHooks | None" = None) -> None:
    """One drawer row. Every rail route is a shell page, so the row always
    navigates in place and claims the active wash when it is the current page.

    ``owner`` supplies the row's alert count and keeps its two dots for the
    watcher to repaint; without one the row counts nothing."""
    base = ("w-full no-underline items-center rounded-[10px] px-3 py-1 "
            "transition-colors hover:bg-white/[0.06]")
    # nav-active is a plain CSS rule, not a Tailwind class: the STOCK wash lives
    # in _NAV_CSS, and [menu].accent re-emits it in the accent colour via
    # theme.build_nav_css (injected after _NAV_CSS) — see the rule's comment
    # there. (The old bg-[var(--q-primary)] class produced no rule at all: the
    # bundled JIT does not emit var(...) arbitraries.)
    state = " nav-active" if path == active else ""
    n = owner.badge_count(path) if owner is not None else 0
    with ui.link(target=route_for(path)).classes(base + state):
        _help_tooltip(path)   # rest the mouse 2 s for this page's guide
        with ui.row().classes("items-center gap-3 w-full no-wrap"):
            rail_dot = _nav_icon(nav_art(path, icon), n, dot=owner is not None)
            ui.label(label).classes("nav-label")
            if owner is not None:
                # ml-auto pushes the open-state dot to the row's right edge, clear
                # of the label — mt-[1px] centres it optically against the cap
                # height.
                open_dot = _alert_dot(n, rail=False).classes("ml-auto mt-[1px]")
                owner.on_row_dots(path, (rail_dot, open_dot))


def _nav_group_link(label: str, icon: str, children, active: str,
                    owner: "OwnerHooks | None" = None) -> None:
    """One flat drawer item for a GROUP: navigates to the group's first page,
    highlights when the active route is any of its children, and carries a dot
    when ANY of its children has alerts (the owner keeps the dots for the
    watcher: ``main._group_alert_refs``). The children themselves render as the top tab strip,
    where the exact per-page counts live."""
    paths = [p for p, _l, _i in children]
    base = ("w-full no-underline items-center rounded-[10px] px-3 py-1 "
            "transition-colors hover:bg-white/[0.06]")
    is_active = active in paths
    state = " nav-active" if is_active else ""
    with ui.link(target=route_for(paths[0])).classes(base + state):
        _help_tooltip(paths[0])   # the group's landing page's guide (2 s rest)
        with ui.row().classes("items-center gap-3 w-full no-wrap"):
            n = (sum(owner.badge_count(p) for p in paths)
                 if owner is not None else 0)
            rail_dot = _nav_icon(nav_art(label, icon), n, dot=owner is not None)
            ui.label(label).classes("nav-label")
            if owner is not None:
                open_dot = _alert_dot(n, rail=False).classes("ml-auto mt-[1px]")
                owner.on_group_dots(label, (rail_dot, open_dot), paths)


def _nav_danger_link(path: str, label: str, icon: str) -> None:
    """Stop All Services — a nav row in LAYOUT, a danger button in COLOUR.

    Its icon and label sit on exactly the same two columns as every other drawer
    item (the ``px-3`` link padding, then the shared 24px ``_nav_icon``-sized
    wrapper, then a ``gap-3``), because a footer whose three rows start at three
    different x-positions reads as broken rather than as emphasis. The rose
    outline alone carries the warning — it is the only item in the rail that does
    something irreversible to the running stack.

    Carries no dot (nothing counts toward shutting the stack down) and claims no
    active state — the navy active wash under a rose outline reads as a rendering
    bug, and the page it opens is a confirm gate you leave immediately.

    The rose icon AND label colours each need their own ``_NAV_CSS`` rule:
    ``theme.build_nav_css`` emits ``.nav-drawer a{color:…!important}`` for
    ``[menu].text``, so anything inherited here silently loses to it.
    """
    # px-[11px], not px-3: box-sizing is border-box, so the 1px outline eats into
    # the padding box and would otherwise push this row's glyph 1px right of every
    # other one. 11 + 1 = the 12px the plain rows use.
    with ui.link(target=path).classes(
            "nav-danger w-full no-underline items-center rounded-[10px] "
            "px-[11px] py-1 mt-[6px] border border-[#e5484d]/[0.32] "
            "transition-colors hover:bg-[#e5484d]/[0.14]"):
        _help_tooltip(path)
        with ui.row().classes("items-center gap-3 w-full no-wrap"):
            # Same 24px box _nav_icon uses, so the glyph lands on the shared
            # column even though this row mounts no dot.
            with ui.element("div").classes(
                    "relative flex items-center justify-center flex-none w-6 h-6"):
                # text-[20px] like every other rail icon: the box is already on the
                # shared column, but a smaller glyph centres inside it 1px off, and
                # at this size that reads as a misalignment rather than a weight.
                ui.icon(nav_art(path, icon)).classes("nav-icon text-[20px]")
            ui.label(label).classes("nav-label font-semibold")


def _nav_section_header(caption: str, count: int, first: bool = False) -> None:
    """A rail section caption (MARKETS / STRATEGY / ACCOUNT) and its item count.

    Two children of ONE fixed-height, position:relative box, each absolutely
    placed so they overlap: the caption row (``.nav-title``, which the existing
    rail rule fades IN as the drawer opens) and a hairline (``.nav-sep``, whose
    rule is the exact inverse). The result is a cross-fade in place — the rail
    shows dividers, the open menu shows captions, and neither state reflows the
    other. Both rules live in ``_NAV_CSS`` because they key off an ANCESTOR's
    hover/focus/pinned state, which no Tailwind utility can express.

    ``count`` is passed in from ``len(entries)`` rather than written down, so a
    section can never advertise a stale number after a page is added.

    Every section but the ``first`` gets a wide top margin. With 2px between rows,
    a 26px caption box alone did not separate the groups by enough to read as a
    break — STRATEGY looked like an eleventh item rather than a new heading. The
    gap does the grouping; the caption only names it. It applies in the collapsed
    rail too, where it spaces the hairlines by the same amount.
    """
    gap = "" if first else " mt-4"
    with ui.element("div").classes(f"relative w-full h-[26px] shrink-0{gap}"):
        ui.element("div").classes(
            "nav-sep absolute left-[10px] right-[10px] top-[12px] h-px "
            "bg-white/[0.07]")
        with ui.row().classes(
                "nav-title absolute inset-0 items-center justify-between "
                "px-3 no-wrap"):
            ui.label(caption).classes(
                "font-mono font-medium tracking-[.15em] text-[10px] "
                "text-[#8891ab] leading-none")
            # Both at least 4.5:1 on the rail (audit UI-19): the caption was
            # 3.5:1 and the count 2.2:1.
            ui.label(f"{count:02d}").classes(
                "font-mono text-[10px] text-[#7a84ad] leading-none")


def _published(entries) -> list:
    """``entries`` as this origin serves them: a page only if its route is
    published, a group only with its published children (so it lands on the
    first of them). In the private app every route resolves, so nothing goes."""
    kept = []
    for entry in entries:
        if entry[0] == "group":
            kind, label, icon, children = entry
            served = [c for c in children if route_for(c[0]) is not None]
            if served:
                kept.append((kind, label, icon, served))
        elif route_for(entry[1]) is not None:
            kept.append(entry)
    return kept


# The menu's pictures: the operator's 3D navigation set (2026-12-05), one
# 96 x 96 PNG per destination under webgui/static/img/nav/, drawn through
# Quasar's ``img:`` icon so it sits in the same 20px box a Material glyph did.
# They were cut from the set's one design sheet and lifted off its navy card
# colour, so they are made for a DARK rail. A rail row is keyed by its route,
# a group by its label (a group has no route of its own); a row the set does not
# cover (Portfolio, More) keeps the Material icon its table names. The
# Material names stay in the tables as that fallback, and the active state shows
# as the row's wash, since a picture takes no accent colour.
_ART_URL = "img:/static/img/nav/{}.png"
NAV_ART = {
    "/desk": "desk",
    "/market": "market-dashboard",   # ic-dashboard, added to the set 2026-12-05
    "/symbol": "symbol",
    "/options/gamma": "dealer-positioning",
    "/options/net-premium-flow": "net-premium-flow",
    "/options/matrix": "opportunity-board",
    "/options/flow": "flow-alerts",
    "Market News": "market-news",
    "Trend & Sentiment": "trend-sentiment",
    "Strategy Tools": "strategy-tools",
    "Options": "options",
    "/options/scalp": "opening-scalp",
    "/options/swing": "strategy-finder",
    "Trade Analyzer": "trade-analyzer",
    "/status": "system-status",
    "/settings": "settings",
    "/terminate": "stop-all",
    LOGOUT_ROUTE: "sign-out",
}


def nav_art(key: str, fallback: str) -> str:
    """The icon a rail row draws: its picture from the set, else ``fallback``."""
    stem = NAV_ART.get(key)
    return _ART_URL.format(stem) if stem else fallback


# The public site's pages, keyed by where each row goes (the path after the
# host, or the home page's fragment), and the picture that says what the page
# is. Keyed on the address rather than the label, so a reworded menu keeps its
# pictures; a page not listed keeps the generic "open in new".
_SITE_ART = {
    "": "home",
    "report.html": "market-report",
    "ideas.html": "trade-ideas",
    "blog.html": "blog",
    "glossary.html": "glossary",
    "#community": "community",
}
_SITE_ICON_FALLBACK = "open_in_new"


def site_link_icon(url: str) -> str:
    """The icon for one row of the site's menu, from the address it opens."""
    scheme_sep = "://"
    if scheme_sep not in str(url):
        return _SITE_ICON_FALLBACK
    rest = str(url).partition(scheme_sep)[2].partition("/")[2]
    page, _, fragment = rest.partition("#")
    if page in ("", "index.html"):
        key = f"#{fragment}" if fragment else ""
    else:
        key = page
    stem = _SITE_ART.get(key)
    return _ART_URL.format(stem) if stem else _SITE_ICON_FALLBACK


def _site_link(label: str, url: str) -> None:
    """One row of the public site's menu: an external link laid out on the
    same two columns as every rail row (the 24px icon box, then the label)."""
    with ui.link(target=url).classes(
            "w-full no-underline items-center rounded-[10px] px-3 py-1 "
            "transition-colors hover:bg-white/[0.06]"):
        with ui.row().classes("items-center gap-3 w-full no-wrap"):
            with ui.element("div").classes(
                    "relative flex items-center justify-center flex-none w-6 h-6"):
                ui.icon(site_link_icon(url)).classes("nav-icon text-[20px]")
            ui.label(label).classes("nav-label")


def _open_phone_menu(drawer) -> None:
    """Slide the menu out on a phone. Its 264px width is the phone CSS's, never
    the drawer's width prop (see the phone block in ``_NAV_CSS``)."""
    drawer.toggle()


def _logo_clicked(drawer, owner: "OwnerHooks | None", mobile) -> None:
    """The app's logo: while Quasar has the drawer in mobile mode it opens the
    menu, otherwise it pins the rail, as it always has. ``mobile`` is the
    browser's answer, sent with the click (``_MOBILE_JS``); anything but a
    plain ``True`` is the desktop case."""
    if mobile is True:
        _open_phone_menu(drawer)
    elif owner is not None:
        owner.on_pin(drawer)


# ── narrated page tours (webgui/tours.py; the player is static/tour/tour.js) ──
# The player and its look are two static files, linked rather than injected so
# their order among the callers' CSS blocks does not matter (every class they
# use is ``ns-tour-*``). The version query is a hash of the files, so a promote
# that changes them is never served from a stale browser cache.
_TOUR_DIR = pathlib.Path(__file__).resolve().parent / "static" / "tour"


def _tour_version() -> str:
    h = hashlib.sha1()
    for name in ("tour.js", "tour.css", "manifest.json"):
        try:
            h.update((_TOUR_DIR / name).read_bytes())
        except OSError:
            pass
    return h.hexdigest()[:10]


_TOUR_V = _tour_version()


def _mount_tour(active: str) -> None:
    """Load the tour player on a page that has a tour, and offer the tour when
    the address asks for it (``?tour=1``, the guide's Watch the tour link)."""
    if not tours.tour_for(active):
        return
    ui.add_head_html(
        f'<link rel="stylesheet" href="{tours.STATIC_URL}/tour.css?v={_TOUR_V}">'
        f'<script src="{tours.STATIC_URL}/tour.js?v={_TOUR_V}"></script>')
    ui.add_body_html(
        f"<script>window.NSTour && NSTour.boot({json.dumps(active)});</script>")


def _tour_button(active: str) -> None:
    """The header's Play tour button, on a page that has a tour. The click is
    handled in the browser, so it is the click that lets the narration play."""
    if not tours.tour_for(active):
        return
    btn = ui.button(icon="play_circle").props(
        'flat round dense color=white size=sm title="Play a narrated tour of this page" '
        'aria-label="Play a narrated tour of this page"').on(
        "click", js_handler=f"() => NSTour.start({json.dumps(active)})")
    tour_mark(btn, tours.CLOSING_KEY)


def build(active: str, *, owner: OwnerHooks | None,
          site_links: Sequence[tuple[str, str]] = ()) -> None:
    """The rail, the header and the group tab strip for the page at ``active``.

    Injects no CSS: each caller injects ``_NAV_CSS`` in its own order among its
    other blocks, because that order decides which equal-specificity rule wins.

    ``owner`` is the private app's hooks. ``None`` is the PUBLIC frame: only the
    pages this origin publishes (``shell.route_for``), never the
    ``PUBLIC_HIDDEN_SECTIONS`` or the System rows, no dots or badges, the logo
    a link to the site's Home, and at the rail's foot ``site_links`` -- the
    public site's menu (``shared.site_nav.site_links``) -- where the owner's
    status card and System rows sit in the app."""
    # Icon rail: laid out at the rail width (or the open width when pinned); the
    # _NAV_CSS :hover rule expands only the ASIDE over the content (see the rail
    # comment there). At or above the phone width (show-if-above) it is laid
    # out as it always was; below it Quasar makes it a closed overlay, the
    # slide-out menu (see the phone block in _NAV_CSS).
    _pinned = bool(owner.pinned()) if owner is not None else False
    # value=None, not True: NiceGUI pins a True drawer open at EVERY width, so a
    # phone opened on a rail laid over the page. None is its "open above the
    # breakpoint" mode (it sets show-if-above and asks the browser on connect).
    drawer = (ui.left_drawer(value=None, bordered=True)
              .classes("nav-drawer" + (" nav-pinned" if _pinned else ""))
              .props(f"behavior=default breakpoint={theme.FRAME_PHONE_PX} "
                     f"show-if-above width={drawer_width(_pinned)}"))
    tour_mark(drawer, "menu")
    _mount_tour(active)
    with drawer:
        # flex-nowrap is load-bearing, and its absence was a LATENT bug this
        # redesign's section gaps finally tripped. NiceGUI's column wraps, and
        # `h-full` caps the height — so as soon as the items are taller than the
        # drawer, the overflow wraps into a SECOND COLUMN at 16 + 35 + 2 = 53px
        # instead of scrolling. Measured: Stop All Services alone jumped to x=53
        # while every other row sat at 16, and in the collapsed rail its corner
        # dot landed at x=82, outside the 68px viewport entirely. Nothing about
        # the row itself was wrong, which is what made it hard to see.
        with ui.column().classes(
                "h-full w-full flex flex-col flex-nowrap gap-[2px]"):
            # The rail's ORDER is data (NAV_SECTIONS), not the sequence of calls
            # here — regrouping the menu is now a list edit, not a render edit.
            # There is no lockup at the top: the brand lives once, in the header,
            # so the rail opens straight onto its first section caption.
            for _i, (caption, entries) in enumerate(NAV_SECTIONS):
                if owner is None:
                    if caption in PUBLIC_HIDDEN_SECTIONS:
                        continue
                    entries = _published(entries)
                    if not entries:
                        continue
                # A None caption renders NO header — the pinned landing block.
                # Note `first` is now never True: index 0 is that block, so the
                # first VISIBLE caption (MARKETS) keeps its mt-4 gap, which is
                # what separates it from the Desk row pinned above. Its header
                # also supplies the hairline that marks the split in the
                # collapsed rail, where captions cross-fade out.
                if caption is not None:
                    _nav_section_header(caption, len(entries), first=(_i == 0))
                for entry in entries:
                    if entry[0] == "group":
                        _kind, _label, _icon, _children = entry
                        _nav_group_link(_label, _icon, _children, active, owner)
                    else:
                        _kind, _path, _label, _icon = entry
                        _nav_link(_path, _label, _icon, active, owner)
            # Machine-level controls, pushed to the FOOT of the rail: mt-auto eats
            # the leftover column height so they sit at the bottom edge (the column
            # is h-full flex-col), while still reading as the last items when the
            # menu is long enough to fill it. A hairline separates them from the
            # workflow pages above.
            # NB: mb-2 for the gap below, NOT my-2 — `my-*` also sets margin-top
            # and would fight the mt-auto that does the pushing.
            # These stay DIRECT children of the column. Wrapping them in a nested
            # ui.column was measured to shift the whole block 37px right of every
            # other row and carry the footer's corner dots outside the 68px rail
            # entirely — the rows are laid out against the drawer's own padding,
            # and an extra flex parent breaks that shared column.
            if owner is not None:
                ui.element("div").classes(
                    "mt-auto mb-2 w-full h-px bg-white/[0.07] shrink-0")
                owner.status_card()
                for path, label, icon in SYSTEM_RAIL:
                    if path == SYSTEM_DANGER_ROUTE:
                        _nav_danger_link(path, label, icon)
                    else:
                        _nav_link(path, label, icon, active, owner)
            elif site_links:
                # The public site's own menu, where the owner's foot sits: the
                # same pushed-down hairline, then a caption naming the site
                # (from SITE_HOST, never a literal), then one row per page.
                ui.element("div").classes(
                    "mt-auto mb-2 w-full h-px bg-white/[0.07] shrink-0")
                _nav_section_header(SITE_HOST.upper(), len(site_links), first=True)
                for label, url in site_links:
                    _site_link(label, url)

    @guard
    def _toggle_pin(e):
        # Pins the rail on a wide window (owner.on_pin(drawer)); opens the
        # slide-out menu on a phone. See _logo_clicked.
        _logo_clicked(drawer, owner, getattr(e, "args", None))

    with ui.header().classes("items-center justify-between px-4"):
        # LEFT: hamburger · brand lockup · hairline · breadcrumb. The breadcrumb
        # reads as a continuation of the brand ("NeuralStrike ▸ Strategy ▸
        # Strategy Tools"), which is why it moved off the right edge — over there
        # it competed with the market pill for the eye and won neither.
        with ui.row().classes("items-center gap-3 no-wrap"):
            # The LOGO is the menu control (2026-08-16) — the hamburger is gone.
            # It is a real button, not a clickable div, so it keeps keyboard focus
            # and activation for free; the wordmark beside it stays inert.
            _mark = brand_mark_src()
            if owner is None:
                # The website's logo goes to the site's Home: a visitor has no
                # pin to set, and the rail stays the unpinned icon rail. On a
                # phone the logo cannot also open the menu, so a menu button,
                # drawn only while the drawer is in mobile mode, does.
                tour_mark(ui.button(icon="menu",
                                    on_click=lambda: _open_phone_menu(drawer)).props(
                    "flat round dense color=white size=sm").classes("ns-phone-only"),
                          "menu")
                if _mark:
                    with ui.link(target=_site_url()).classes(
                            "brand-mark-btn no-underline"):
                        ui.html(f'<img src="{html.escape(_mark)}" '
                                f'class="brand-mark" alt="">')
            elif _mark:
                with ui.button().on("click", _toggle_pin, js_handler=_MOBILE_JS).props(
                        "flat dense").classes("brand-mark-btn"):
                    ui.html(f'<img src="{html.escape(_mark)}" '
                            f'class="brand-mark" alt="">')
                    ui.tooltip(nav_pin_tooltip()).props("delay=350")
            else:
                # No logo file → fall back to the hamburger rather than losing the
                # ONLY way to pin the menu. brand_mark_src returns "" for a missing
                # asset, so this is a real path, not a defensive flourish.
                ui.button(icon="menu").on("click", _toggle_pin, js_handler=_MOBILE_JS).props(
                    "flat round dense color=white size=sm").tooltip(nav_pin_tooltip())
            ui.html(brand_lockup_html(mark=False)).classes("ns-phone-hide")
            ui.element("div").classes(
                "ns-phone-hide w-px h-[22px] bg-white/[0.09] mx-1 flex-none")
            with tour_mark(ui.row().classes("items-center gap-2 no-wrap"), "trail"):
                _trail = breadcrumb_trail(active)
                _last_crumb = None
                for _i, _crumb in enumerate(_trail):
                    _leaf = _i == len(_trail) - 1
                    if _i:
                        # A phone keeps the leaf alone, so the caret before
                        # the leaf goes with the context crumbs before it.
                        ui.icon("chevron_right").classes(
                            "ns-phone-hide text-[14px] text-[#5d6a88]")
                    # Only the last crumb is the thing you are looking at; the
                    # ancestors stay muted so the trail reads as context.
                    _last_crumb = ui.label(_crumb).classes(
                        _CRUMB_LEAF if _leaf else f"ns-phone-hide {_CRUMB_CONTEXT}")
                # A hidden slot for the page's own active view, filled by
                # bind_breadcrumb_leaf when the page has subtabs (see the
                # function). Built here, always, so a page never has to reach
                # into the header to create one.
                _leaf_caret = ui.icon("chevron_right").classes(
                    "text-[14px] text-[#5d6a88]")
                _leaf_label = ui.label("").classes(_CRUMB_LEAF)
                _leaf_caret.set_visibility(False)
                _leaf_label.set_visibility(False)
                _breadcrumb_leaf.clear()
                _breadcrumb_leaf.update({"caret": _leaf_caret,
                                         "label": _leaf_label,
                                         "parent": _last_crumb})
        # RIGHT: the session countdown, then the market-status pill. The
        # countdown was the Desk's first strip tile until 2026-11-30 (by
        # request); here it is on every page. The design's search pill and
        # notification bell are deliberately not ported — see the design doc's
        # "Rejected" section.
        with ui.row().classes("items-center gap-3 no-wrap"):
            _tour_button(active)
            with tour_mark(ui.row().classes("items-center gap-3 no-wrap"), "market"):
                with ui.element("div").classes("ns-phone-hide"):
                    session_clock.mount()
                mount_market_pill()

    # Sub-menu TAB STRIP (2026-07-11): the active group's child pages as
    # folder-style tabs across the top of the page (.compact-tabs in _NAV_CSS).
    # Clicking a tab navigates; the per-page alert badges float on the tabs. A
    # SUBTAB slot sits directly beneath the strip — a page with its own view tabs
    # (e.g. Gamma's GEX/Charm/DEX/Vanna/Flow/Term) renders them there via
    # ``shell.subtab_slot()`` so they read as a second tab level, not page chrome.
    _SUBTAB_SLOT["el"] = None
    children = _group_children(active)
    if owner is None:
        children = [c for c in children or () if route_for(c[0]) is not None]
        # A group the website publishes ONE page of (Trade Analyzer: only the
        # Rank Board) gets no strip: a single tab leads nowhere. The page keeps
        # the flat pages' subtab slot below instead.
        if len(children) < 2:
            children = []
    if children:
        with ui.element("div").classes("w-full px-2 pt-1"):
            strip = ui.tabs(value=active).classes("compact-tabs w-full").props(
                "dense no-caps align=left inline-label")
            with strip:
                for path, label, _icon in children:
                    with ui.tab(path, label=label):
                        _help_tooltip(path)   # rest the mouse 2 s for the guide
                        if owner is not None:
                            owner.on_tab_badge(
                                path, _count_badge(owner.badge_count(path)))
            # Tabs are named by PRIVATE route; navigate_to resolves the address
            # this origin serves it at (the identity in the app).
            strip.on_value_change(lambda e: navigate_to(e.value)
                                  if e.value != active else None)
            _SUBTAB_SLOT["el"] = ui.element("div").classes("w-full pl-3")
    else:
        # Flat pages (no group strip) still get the slot so a page's own view
        # tabs (e.g. Portfolio Holdings/Sectors/Performance) mount at the top in
        # the same position as the group pages' subtabs.
        with ui.element("div").classes("w-full px-2 pt-1"):
            _SUBTAB_SLOT["el"] = ui.element("div").classes("w-full")
