"""The app's frame (``webgui/frame.py``): the rail, header and tab strip that
both Tier-1 processes build with (docs/plans/2026-12-04-one-site-design.md).

The private app's frame is pinned by ``test_shell.py``, which still reaches it
through ``main``; this file pins the seam itself and, from Task 3 on, the
frame's public mode.
"""
import ast
import pathlib

import pytest

_WEBGUI = pathlib.Path(__file__).resolve().parents[1]


def test_logout_route_matches_the_login_page():
    import frame
    import login_page
    assert frame.LOGOUT_ROUTE == login_page.LOGOUT_ROUTE


_MOVED = (
    "OPTIONS_CHILDREN", "SENTIMENT_CHILDREN", "OPTIONS_RAIL", "MARKET_NEWS_CHILDREN",
    "STRATEGY_TOOLS_CHILDREN", "TRADE_CHILDREN", "FLAT_NAV", "MORE_CHILDREN",
    "SETTINGS_CHILDREN", "SYSTEM_RAIL", "SYSTEM_DANGER_ROUTE", "SYSTEM_SECTION",
    "_NAV_GROUPS", "_sec_group", "_sec_page", "NAV_SECTIONS", "_group_children",
    "_NAV_LABEL", "breadcrumb_trail", "nav_pin_tooltip", "window_title",
    "market_status_parts", "market_pill_parts", "mount_market_pill",
    "_PILL_REFRESH_SEC", "NAV_WIDTH_RAIL", "NAV_WIDTH_OPEN", "drawer_width",
    "_NAV_CSS", "_help_tooltip", "_count_badge", "_set_badge", "_alert_dot",
    "_set_alert", "_nav_icon", "_nav_section_header",
)


def test_main_reexports_the_moved_names():
    """Pages and tests have reached for these through ``main`` for months; the
    move must leave each one the SAME object there."""
    import frame
    import main
    for name in _MOVED:
        assert getattr(main, name) is getattr(frame, name), name


def test_the_market_hours_window_has_one_home():
    """The header pill (in the frame) and the scanner chime (in ``alerts``)
    read the same 08:00-15:00 CT gate, from a module the seam may import --
    ``alerts`` imports the scanner page, which the frame never may."""
    import alerts
    import market_hours
    assert alerts.in_market_hours is market_hours.in_market_hours
    assert alerts.CT is market_hours.CT
    tree = ast.parse((_WEBGUI / "market_hours.py").read_text(encoding="utf-8"))
    imported = {(n.module if isinstance(n, ast.ImportFrom) else a.name).split(".")[0]
                for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))
                for a in (n.names if isinstance(n, ast.Import) else [n])}
    assert imported <= {"datetime", "zoneinfo", "shared"}, imported


# --- the public mode (Task 3) -----------------------------------------------


_SITE = "https://neuralstrike.co/"
_LINKS = [("Home", _SITE), ("Market report", _SITE + "report.html")]


# The shell's per-build handoff is put back after every test by the autouse
# ``_restore_shell_handoff`` in ``webgui/conftest.py``.


@pytest.fixture
def published():
    import live_screens
    import shell
    shell.publish(live_screens.PUBLIC_ROUTES)
    yield live_screens.PUBLIC_ROUTES
    shell.unpublish()


def _built(active, *, owner=None, site_links=()):
    """Every element ``frame.build`` makes, under the REAL ``ui``: what a
    visitor is served, not a record of calls (``test_live_main._rendered``)."""
    import frame
    from nicegui import ui
    before = set(ui.context.client.elements)
    frame.build(active, owner=owner, site_links=site_links)
    return [e for k, e in ui.context.client.elements.items() if k not in before]


def _texts(elements):
    out = []
    for e in elements:
        v = getattr(e, "text", None)
        if isinstance(v, str) and v:
            out.append(v)
        label = getattr(e, "_props", {}).get("label")
        if isinstance(label, str) and label:
            out.append(label)
    return out


def _targets(elements):
    """Every address the frame points a visitor at: link hrefs and the
    ``href=`` inside ``ui.html`` markup."""
    import re
    out = []
    for e in elements:
        props = getattr(e, "_props", {})
        for key in ("href", "to"):
            if isinstance(props.get(key), str):
                out.append(props[key])
        out += re.findall(r'href="([^"]*)"', str(props.get("innerHTML", "")))
    return out


def _site_url():
    import repo_paths
    return f"https://{repo_paths.SITE_HOST}/"


def test_public_frame_links_only_to_published_routes_or_the_site(published):
    """Review Focus 1: the public rail must never advertise a private page."""
    targets = _targets(_built("/options/gamma", site_links=_LINKS))
    assert targets, "no links at all would make this vacuous"
    allowed = set(published.values())
    bad = [t for t in targets
           if t not in allowed and not t.startswith(_site_url())]
    assert bad == []


def test_public_frame_builds_no_account_or_system_rows(published):
    texts = set(_texts(_built("/options/gamma", site_links=_LINKS)))
    for hidden in ("Portfolio", "More", "System Status", "Settings",
                   "Stop All Services", "Sign out", "ACCOUNT"):
        assert hidden not in texts, hidden
    assert not any(t.startswith("Data feed") for t in texts)


def test_public_frame_hides_unpublished_pages(published):
    """Since 2026-12-04 every rail row of MARKETS and STRATEGY is published;
    what stays hidden is three of Trade Analyzer's four screens (the owner's
    last analysis), so the group lands on the Rank Board and links no other."""
    made = _built("/options/gamma")
    texts = set(_texts(made))
    for kept in ("Symbol", "Opening Scalp", "Trade Analyzer",
                 "Dealer Positioning", "Flow Alerts", "Strategy Finder"):
        assert kept in texts, kept
    targets = _targets(made)
    assert "/rank-board" in targets
    for gone in ("/trade", "/trade/evidence", "/trade/plan"):
        assert gone not in targets, gone


def test_a_public_caption_counts_only_the_rows_it_keeps(published):
    import frame
    texts = _texts(_built("/options/gamma"))
    # STRATEGY keeps all five since 2026-12-04 (Trade Analyzer by its Rank
    # Board alone).
    i = texts.index("STRATEGY")
    assert texts[i + 1] == "05"
    assert frame.PUBLIC_HIDDEN_SECTIONS == ("ACCOUNT",)


def test_a_partly_published_group_lands_on_its_first_published_child():
    """Review Focus 2: a group whose first child is unpublished must not link
    to it; it lands on the first child this origin serves."""
    import shell
    from nicegui import ui
    shell.publish({"/sentiment/rrg": "/rrg", "/desk": "/desk"})
    try:
        made = _built("/sentiment/rrg")
    finally:
        shell.unpublish()
    links = [e for e in made if isinstance(e, ui.link)]
    assert "/rrg" in [e._props.get("href") for e in links]
    assert "/market" not in _targets(made)
    # One published child: no strip at all (a single tab leads nowhere), and
    # never a tab for the unpublished pages.
    assert not [e for e in made if isinstance(e, ui.tab)]


def test_public_frame_builds_no_dots_or_badges(published):
    from nicegui import ui
    made = _built("/options/scanner")
    assert not [e for e in made if isinstance(e, ui.badge)]
    for e in made:
        assert "nav-alert-rail" not in e.classes
        assert "nav-alert-open" not in e.classes


def test_building_twice_leaves_no_module_state(published):
    """Review Focus 3: the public process serves every visitor from one module;
    a build must not leave anything behind in it.

    The two exceptions are ``shell``'s per-build handoff (``_SUBTAB_SLOT``,
    ``_breadcrumb_leaf``), which every build REWRITES so the page it is building
    finds its own slot -- in both processes, since before this frame. What is
    pinned for them is that a build replaces their contents and never grows
    them."""
    import copy

    import frame
    import shell

    handoff = {"_SUBTAB_SLOT": shell._SUBTAB_SLOT,
               "_breadcrumb_leaf": shell._breadcrumb_leaf}

    def snapshot():
        return {k: copy.copy(v) for k, v in vars(frame).items()
                if isinstance(v, (dict, list, set)) and not k.startswith("__")
                and k not in handoff}

    before = snapshot()
    _built("/options/gamma", site_links=_LINKS)
    keys_once = {k: set(v) for k, v in handoff.items()}
    _built("/desk", site_links=_LINKS)
    after = snapshot()
    assert before.keys() == after.keys()
    for k in before:
        assert before[k] == after[k], k
    assert {k: set(v) for k, v in handoff.items()} == keys_once


def test_the_logo_goes_home_on_the_public_origin(published):
    import frame
    from nicegui import ui
    made = _built("/desk")
    home = [e for e in made if isinstance(e, ui.link)
            and e._props.get("href") == _site_url()]
    assert home, "the logo must link to the site's Home"
    assert any('class="brand-mark"' in str(c._props.get("innerHTML", ""))
               for h in home for c in h.descendants())
    # The one button besides Play tour (the Desk has a tour) is the phone-only
    # menu button (Task 4): no pin control.
    buttons = [e for e in made if isinstance(e, ui.button)
               and e._props.get("icon") != "play_circle"]
    assert [b._props.get("icon") for b in buttons] == ["menu"]
    assert "ns-phone-only" in buttons[0].classes
    assert frame.nav_pin_tooltip() not in _texts(made)


def test_site_links_section_lists_each_link(published):
    import repo_paths
    from nicegui import ui
    made = _built("/desk", site_links=_LINKS)
    assert repo_paths.SITE_HOST.upper() in _texts(made)
    hrefs = [e._props.get("href") for e in made if isinstance(e, ui.link)]
    for _label, url in _LINKS:
        assert url in hrefs
    assert {"Home", "Market report"} <= set(_texts(made))


# The public site's menu as ``site_nav.site_links`` gives it, and the picture
# each row should wear (the operator's 3D set, 2026-12-05): what the page IS,
# never one "open in new" on every row.
_ART = "img:/static/img/nav/{}.png"
_SITE_ROWS = [
    (("Home", _SITE), _ART.format("home")),
    (("Market report", _SITE + "report.html"), _ART.format("market-report")),
    (("Trade ideas", _SITE + "ideas.html"), _ART.format("trade-ideas")),
    (("Blog", _SITE + "blog.html"), _ART.format("blog")),
    (("Glossary", _SITE + "glossary.html"), _ART.format("glossary")),
    (("Community", _SITE + "#community"), _ART.format("community")),
]


def test_each_site_row_wears_an_icon_for_what_it_opens():
    import frame
    for (_label, url), icon in _SITE_ROWS:
        assert frame.site_link_icon(url) == icon, url


def test_a_site_page_with_no_icon_of_its_own_keeps_the_generic_one():
    import frame
    assert frame.site_link_icon(_SITE + "newpage.html") == "open_in_new"
    assert frame.site_link_icon("not a url") == "open_in_new"


def test_the_rail_foot_draws_each_site_rows_icon(published):
    from nicegui import ui
    made = _built("/desk", site_links=[link for link, _icon in _SITE_ROWS])
    names = [e._props.get("name") for e in made if isinstance(e, ui.icon)]
    for _link, icon in _SITE_ROWS:
        assert icon in names, icon
    assert "open_in_new" not in names


# The rail's own rows that the 3D set draws: a page by its route, a group by
# its label (a group has no route of its own). Portfolio and More are not in
# the set and keep their Material icons.
_RAIL_ART = {
    "/desk": "desk", "/market": "market-dashboard", "/symbol": "symbol",
    "/options/gamma": "dealer-positioning",
    "/options/net-premium-flow": "net-premium-flow",
    "/options/matrix": "opportunity-board",
    "/options/flow": "flow-alerts", "Market News": "market-news",
    "Trend & Sentiment": "trend-sentiment",
    "Strategy Tools": "strategy-tools", "Options": "options",
    "/options/scalp": "opening-scalp", "/options/swing": "strategy-finder",
    "Trade Analyzer": "trade-analyzer",
    "/status": "system-status", "/settings": "settings",
    "/terminate": "stop-all", "/logout": "sign-out",
}


def test_each_rail_row_in_the_set_wears_its_picture():
    import frame
    for key, stem in _RAIL_ART.items():
        assert frame.nav_art(key, "x") == _ART.format(stem), key


def test_a_row_outside_the_set_keeps_its_material_icon():
    import frame
    assert frame.nav_art("/portfolio", "account_balance") == "account_balance"
    assert frame.nav_art("More", "more_horiz") == "more_horiz"


def test_every_key_in_the_set_is_a_row_the_rail_draws():
    """A renamed group or a moved route would silently drop its picture."""
    import frame
    keys = {path for path, _l, _i in frame.SYSTEM_RAIL}
    # ("group", label, icon, children) | ("page", route, label, icon): the
    # second field is the key either way.
    keys |= {entry[1] for _caption, entries in frame.NAV_SECTIONS
             for entry in entries}
    assert set(frame.NAV_ART) <= keys, set(frame.NAV_ART) - keys


def test_every_picture_is_a_96px_png_on_disk():
    import frame
    import shell
    from PIL import Image
    stems = set(frame.NAV_ART.values()) | set(frame._SITE_ART.values())
    assert len(stems) == 24     # Market Dashboard's joined on 2026-12-05
    for stem in stems:
        path = shell._STATIC_DIR / "img" / "nav" / f"{stem}.png"
        assert path.is_file(), path
        with Image.open(path) as im:
            assert (im.format, im.size, im.mode) == ("PNG", (96, 96), "RGBA"), stem


def test_the_rail_draws_the_desk_picture_on_both_origins(published):
    from nicegui import ui
    for owner in (None, _stub_owner([])):
        made = _built("/desk", owner=owner)
        names = [e._props.get("name") for e in made if isinstance(e, ui.icon)]
        assert _ART.format("desk") in names
        assert _ART.format("dealer-positioning") in names
        assert "space_dashboard" not in names


def test_no_site_links_no_section(published):
    import repo_paths
    made = _built("/desk", site_links=())
    assert repo_paths.SITE_HOST.upper() not in _texts(made)


def _stub_owner(calls):
    import frame
    return frame.OwnerHooks(
        badge_count=lambda _p: 0,
        on_row_dots=lambda *_a: None,
        on_group_dots=lambda *_a: None,
        on_tab_badge=lambda *_a: None,
        status_card=lambda: calls.append("status_card"),
        pinned=lambda: False,
        on_pin=lambda _d: None,
    )


def test_the_owner_frame_is_unchanged_by_public_mode():
    """The private app still gets everything: the ACCOUNT caption, every
    System row, the status card once, and no site-links section."""
    import frame
    import repo_paths
    calls = []
    made = _built("/desk", owner=_stub_owner(calls), site_links=_LINKS)
    texts = set(_texts(made))
    assert "ACCOUNT" in texts
    for _path, label, _icon in frame.SYSTEM_RAIL:
        assert label in texts, label
    assert calls == ["status_card"]
    assert repo_paths.SITE_HOST.upper() not in texts


# --- the phone layout (Task 4) ----------------------------------------------

def _drawer(made):
    from nicegui import ui
    found = [e for e in made if isinstance(e, ui.left_drawer)]
    assert len(found) == 1
    return found[0]


def test_the_drawer_switches_to_an_overlay_below_the_phone_width(published):
    from pages.options import theme
    props = _drawer(_built("/desk"))._props
    assert props.get("behavior") == "default"
    assert str(props.get("breakpoint")) == str(theme.FRAME_PHONE_PX)
    assert props.get("show-if-above") is True


def test_the_drawer_is_not_forced_open_on_a_phone(published):
    """Measured at 390px: ``value=True`` left the rail open over the page, since
    NiceGUI pins a True drawer open at every width. ``None`` lets the
    breakpoint decide."""
    assert _drawer(_built("/desk")).value is None


def test_the_owner_drawer_is_the_same_overlay():
    from pages.options import theme
    props = _drawer(_built("/desk", owner=_stub_owner([])))._props
    assert props.get("behavior") == "default"
    assert str(props.get("breakpoint")) == str(theme.FRAME_PHONE_PX)


def test_the_phone_rules_follow_quasars_mobile_drawer():
    """ONE source decides "phone": Quasar's own mobile mode (``q-drawer--mobile``,
    set when the layout width is at or under ``breakpoint``). A width media query
    beside it disagreed at the edge (Quasar's test is inclusive and counts the
    scrollbar): at exactly 960 the drawer was a closed overlay while the CSS hid
    the website's menu button, so neither origin could open the menu."""
    import frame
    css = frame._NAV_CSS
    assert "@media" not in css, "a width query is a second source for 'phone'"
    for rule in (".q-drawer--mobile > .nav-drawer .nav-label",
                 ".q-drawer--mobile > .nav-drawer .nav-sep",
                 "body:has(.q-drawer--mobile) .ns-phone-hide",
                 "body:has(.q-drawer--mobile) .ns-phone-only"):
        assert rule in css, rule


def test_the_phone_menu_is_the_open_width_without_touching_the_prop():
    """The slide-out is the OPEN menu (264px), set in CSS on the mobile drawer
    and on its closed position. The width PROP is never changed, so a tablet
    turned from portrait to landscape gets its 68px rail back, not a 264px
    rail with faded labels and the page pushed 264px right."""
    import frame
    css = frame._NAV_CSS
    assert f"width: {frame.NAV_WIDTH_OPEN}px !important" in \
        css.split(".q-drawer.q-drawer--mobile {", 1)[1].split("}", 1)[0]
    closed = css.split(".q-drawer.q-drawer--mobile.q-layout--prevent-focus {", 1)[1]
    assert f"translateX(-{frame.NAV_WIDTH_OPEN}px) !important" in closed.split("}", 1)[0]
    d = _FakeDrawer()
    frame._open_phone_menu(d)
    assert d.toggled == 1 and d.width is None, "the width prop must not move"


class _FakeDrawer:
    def __init__(self):
        self.toggled = 0
        self.width = None

    def toggle(self):
        self.toggled += 1

    def props(self, s):
        self.width = s
        return self


def _owner(pins):
    import frame
    return frame.OwnerHooks(
        badge_count=lambda _p: 0, on_row_dots=lambda *_a: None,
        on_group_dots=lambda *_a: None, on_tab_badge=lambda *_a: None,
        status_card=lambda: None, pinned=lambda: False, on_pin=pins.append)


def test_the_logo_opens_the_drawer_on_a_phone():
    """Review Focus 4: on a phone the logo must open the menu -- the pin has
    nothing to pin there -- and on a desktop it must still pin. The browser
    says which with the click (is Quasar's drawer in mobile mode?)."""
    import frame
    pins = []
    phone = _FakeDrawer()
    frame._logo_clicked(phone, _owner(pins), True)
    assert phone.toggled == 1 and pins == []
    desk = _FakeDrawer()
    frame._logo_clicked(desk, _owner(pins), False)
    assert desk.toggled == 0 and pins == [desk]


def test_an_unreadable_answer_keeps_the_desktop_pin():
    import frame
    for odd in (None, "true", 1, [], {"mobile": True}):
        pins = []
        d = _FakeDrawer()
        frame._logo_clicked(d, _owner(pins), odd)
        assert d.toggled == 0 and pins == [d], odd


def test_the_logo_sends_the_browsers_answer_with_the_click():
    """No round trip after the tap: ``ui.run_javascript`` times out after a
    second, and a slow phone then fell through to the PIN, saving the flipped
    pin to the owner's settings and opening nothing. The click carries the
    answer instead."""
    import frame
    from nicegui import ui
    made = _built("/desk", owner=_owner([]))
    logos = [e for e in made if isinstance(e, ui.button)
             and "brand-mark-btn" in e.classes]
    assert len(logos) == 1
    handlers = [listener.js_handler for listener in logos[0]._event_listeners.values()
                if listener.type == "click"]
    assert handlers and all(h and "q-drawer--mobile" in h for h in handlers), handlers
    import inspect
    assert "run_javascript(" not in inspect.getsource(frame), "no round trip after the tap"


def test_the_public_frame_has_a_phone_menu_button(published):
    from nicegui import ui
    buttons = [e for e in _built("/desk") if isinstance(e, ui.button)
               and e._props.get("icon") != "play_circle"]     # the Play tour button
    assert len(buttons) == 1
    assert buttons[0]._props.get("icon") == "menu"
    assert "ns-phone-only" in buttons[0].classes


def test_the_play_tour_button_shows_only_where_a_tour_exists(published):
    from nicegui import ui
    icons = lambda r: [e._props.get("icon") for e in _built(r)  # noqa: E731
                       if isinstance(e, ui.button)]
    assert "play_circle" in icons("/desk")
    assert "play_circle" not in icons("/guide")


# --- the group strips a published page used to draw itself ---------------------
# Until 2026-12-04 the public Strategy Tools and the two news pages each drew a
# tab strip of their own (pages/options/strategy_strip.py, pages/news_strip.py),
# because the public origin had no frame. The frame's strip replaces both, so
# the same tab sets are pinned here, on the frame.

def _strip(made):
    from nicegui import ui
    strips = [e for e in made if isinstance(e, ui.tabs)]
    assert len(strips) == 1, f"{len(strips)} tab strips"
    return strips[0], [t._props["name"] for t in made if isinstance(t, ui.tab)]


@pytest.mark.parametrize("active", ["/options/calculator", "/options/simulator",
                                    "/options/expected-move"])
def test_the_public_strategy_tools_strip_is_the_three_tools(published, active):
    import frame
    strip, names = _strip(_built(active))
    assert strip.value == active
    want = [r for r, _l, _i in frame.STRATEGY_TOOLS_CHILDREN if r in published]
    assert names == want == ["/options/calculator", "/options/simulator",
                             "/options/expected-move"]


@pytest.mark.parametrize("active", ["/news", "/news/x"])
def test_the_public_market_news_strip_is_headlines_and_x_feed(published, active):
    strip, names = _strip(_built(active))
    assert strip.value == active
    assert names == ["/news", "/news/x"]


def test_a_tool_this_origin_does_not_serve_has_no_tab():
    """The strip keeps only what is published: an unpublished tool is no tab
    (it would navigate a visitor to a page this origin cannot serve)."""
    import shell
    shell.publish({"/options/calculator": "/calculator",
                   "/options/expected-move": "/expected-move"})
    try:
        _strip_el, names = _strip(_built("/options/calculator"))
    finally:
        shell.unpublish()
    assert names == ["/options/calculator", "/options/expected-move"]


def test_a_group_with_one_published_page_draws_no_strip():
    """The website publishes ONE of Trade Analyzer's four screens (the Rank
    Board). A strip of one tab is a control that goes nowhere; the page keeps
    the flat pages' subtab slot instead."""
    import shell
    from nicegui import ui

    import frame
    shell.publish({"/trade/board": "/rank-board", "/desk": "/desk"})
    try:
        made = _built("/trade/board")
        slot = frame._SUBTAB_SLOT["el"]
    finally:
        shell.unpublish()
    assert not [e for e in made if isinstance(e, ui.tabs)]
    assert slot is not None, "the page lost its subtab slot"


def test_the_app_keeps_every_trade_analyzer_tab():
    import frame
    _strip_el, names = _strip(_built("/trade/board", owner=_owner([])))
    assert names == [r for r, _l, _i in frame.TRADE_CHILDREN]


# --- the frame's fixed sizes (frame_geometry.py) -----------------------------
# The rail width and the header height must be numbers the frame actually
# draws at, held in the one module that imports nothing.

def test_the_frame_takes_its_sizes_from_frame_geometry():
    import frame
    import frame_geometry as g
    assert (frame.NAV_WIDTH_RAIL, frame.NAV_WIDTH_OPEN, frame.HEADER_PX) == (
        g.NAV_WIDTH_RAIL, g.NAV_WIDTH_OPEN, g.HEADER_PX)


def test_the_header_height_is_fixed_at_header_px():
    """A header that sized itself to its content could grow by a pixel and
    move every page below it."""
    import re

    import frame
    rules = re.findall(r"\.q-header\s*\{([^}]*)\}", frame._NAV_CSS)
    heights = [m for r in rules for m in re.findall(r"(?<![-\w])height:\s*(\d+)px", r)]
    assert heights == [str(frame.HEADER_PX)]


def test_account_is_hidden_by_rule_even_when_its_pages_are_published():
    """The design's rule, not an accident of today's route map: were a page in
    ACCOUNT (or a System route) ever published, the public frame still builds
    no ACCOUNT section. The real map publishes none of them, so a test on it
    passed with the rule deleted."""
    import shell

    import frame
    shell.publish({"/desk": "/desk", "/portfolio": "/p", "/eod": "/eod",
                   "/manuals": "/manuals", "/status": "/status",
                   "/settings": "/settings"})
    try:
        made = _built("/desk")
    finally:
        shell.unpublish()
    texts = set(_texts(made))
    assert "Desk" in texts, "the stub map built nothing -- this would be vacuous"
    for hidden in ("ACCOUNT", "Portfolio", "More", "System Status", "Settings",
                   "Sign out", "Stop All Services"):
        assert hidden not in texts, hidden
    assert not [t for t in _targets(made) if t in ("/p", "/eod", "/manuals",
                                                    "/status", "/settings")]


def test_the_hidden_sections_name_real_captions():
    """A renamed caption would switch the rule off without a sound."""
    import frame
    captions = {caption for caption, _entries in frame.NAV_SECTIONS}
    assert set(frame.PUBLIC_HIDDEN_SECTIONS) <= captions
