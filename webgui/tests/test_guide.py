"""Tests for How to Use This App (webgui/pages/guide.py).

The guide is a manual, and manuals rot silently. These tests make the two ways
it would rot fail loudly: a page published on the website that the tour does
not describe, and a page the tour describes that no longer exists.
"""
import ast
import inspect

import frame
import live_screens
import screen_names
import shell
from pages import guide


def _all_pages():
    return [p for s in guide.SECTIONS for p in s.pages]


# ── the content stays in step with the site ────────────────────────────────
def test_every_published_page_is_in_the_tour():
    """A screen added to the website without a paragraph here fails."""
    described = {p.route for p in _all_pages()}
    published = {s.private_route for s in live_screens.SCREENS} - {guide.ROUTE}
    missing = sorted(published - described)
    assert not missing, f"published but not in How to Use This App: {missing}"


def test_every_page_in_the_tour_is_a_real_menu_page():
    rail = {r for r, _l, _i in frame.OPTIONS_RAIL + frame.FLAT_NAV}
    for _label, _icon, children in frame._NAV_GROUPS:
        rail.update(r for r, _l, _i in children)
    for page in _all_pages():
        assert page.route in rail, page.route
        assert screen_names.name(page.route)   # raises on an unknown route
        assert page.what.strip() and page.how, page.route


def test_no_page_is_described_twice():
    routes = [p.route for p in _all_pages()]
    assert len(routes) == len(set(routes))


def test_the_first_visit_names_only_pages_in_the_tour():
    described = {p.route for p in _all_pages()}
    for route, _why in guide.FIRST_VISIT:
        assert route in described, route


def test_the_guide_sits_alone_under_help_at_the_end_of_the_menu():
    caption, entries = frame.NAV_SECTIONS[-1]
    assert caption == "HELP"
    assert [e[1] for e in entries] == [guide.ROUTE]


def test_the_public_route_differs_from_the_private_one():
    screen = next(s for s in live_screens.SCREENS if s.private_route == guide.ROUTE)
    assert screen.route == "/how-to-use"
    assert screen.module == "guide"
    assert screen.title == "How to Use This App"


# ── it is pure content ─────────────────────────────────────────────────────
def test_the_page_reads_and_writes_nothing():
    """No bus, no settings, no button: it is text and links."""
    tree = ast.parse(inspect.getsource(guide))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module)
    assert "bus_client" not in imported
    assert "app_settings" not in imported
    assert "ui.button(" not in inspect.getsource(guide)


# ── the rendered page ───────────────────────────────────────────────────────
def _render():
    from nicegui import ui
    with ui.card() as host:
        guide.render()
    return host


def _texts(host):
    from nicegui import ui
    return {e.text for e in host.descendants() if isinstance(e, ui.label)}


def _links(host):
    from nicegui import ui
    return [e.props.get("href") for e in host.descendants()
            if isinstance(e, ui.link)]


def test_the_private_app_lists_every_page_at_its_own_address():
    shell.unpublish()
    host = _render()
    texts = _texts(host)
    for page in _all_pages():
        assert screen_names.name(page.route) in texts, page.route
        assert page.what in texts, page.route
    hrefs = set(_links(host))
    for page in _all_pages():
        assert page.route in hrefs, page.route


def test_the_public_site_links_to_its_own_addresses_and_drops_the_rest():
    shell.publish(live_screens.PUBLIC_ROUTES)
    try:
        host = _render()
    finally:
        shell.unpublish()
    texts = _texts(host)
    hrefs = set(_links(host))
    for page in _all_pages():
        public = live_screens.PUBLIC_ROUTES.get(page.route)
        if public is None:
            assert screen_names.name(page.route) not in texts, page.route
        else:
            assert public in hrefs, page.route
            assert page.route not in hrefs or page.route == public, page.route


def test_each_card_says_where_the_page_sits_in_the_menu():
    assert guide.menu_path("/options/income") == \
        "In the menu: Strategy > Options > Income Window"
    shell.unpublish()
    texts = _texts(_render())
    for page in _all_pages():
        assert guide.menu_path(page.route) in texts, page.route
