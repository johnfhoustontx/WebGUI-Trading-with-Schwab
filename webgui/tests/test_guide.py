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
        assert page.short.strip() and page.what.strip() and page.how, page.route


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


def _tiles(route):
    """The tiles with ``route`` picked."""
    from nicegui import ui
    with ui.card():
        tiles = guide._Tiles()
        tiles.show("")
    if route != tiles.picked:
        tiles.pick(route)
    return tiles


def _details(tiles, route):
    """(what it is, where Open this page goes) from ``route``'s details panel.
    One set of tiles serves every page: drawing them again for each is slow."""
    tiles.pick(route)
    page, _href = tiles.found[route]
    assert page.what in _texts(tiles.panel)
    assert set(page.how) <= _texts(tiles.panel)
    return page.what, _links(tiles.panel)[0]


def _links(host):
    from nicegui import ui
    return [e.props.get("href") for e in host.descendants()
            if isinstance(e, ui.link)]


def test_the_private_app_lists_every_page_at_its_own_address():
    shell.unpublish()
    host = _render()
    texts = _texts(host)
    tiles = _tiles("/desk")
    for page in _all_pages():
        assert screen_names.name(page.route) in texts, page.route
        assert page.short in texts, page.route
        what, href = _details(tiles, page.route)
        assert what == page.what, page.route
        assert href == page.route


def test_the_public_site_links_to_its_own_addresses_and_drops_the_rest():
    shell.publish(live_screens.PUBLIC_ROUTES)
    try:
        host = _render()
        texts = _texts(host)
        tiles = _tiles("/desk")
        for page in _all_pages():
            public = live_screens.PUBLIC_ROUTES.get(page.route)
            if public is None:
                assert screen_names.name(page.route) not in texts, page.route
            else:
                assert page.short in texts, page.route
                assert _details(tiles, page.route) == (page.what, public)
        assert guide.DISCLAIMER in texts
        assert not {h for h in _links(host) if h.startswith("/")
                    and h.split("?")[0] not in live_screens.PUBLIC_ROUTES.values()}
    finally:
        shell.unpublish()


def test_each_page_says_where_the_page_sits_in_the_menu():
    assert guide.menu_path("/options/income") == \
        "In the menu: Strategy > Options > Income Window"
    shell.unpublish()
    tiles = _tiles("/desk")
    for page in _all_pages():
        tiles.pick(page.route)
        assert guide.menu_path(page.route) in _texts(tiles.panel)


# ── picking and searching ───────────────────────────────────────────────────
def _shown(element):
    return "hidden" not in element.classes and element.visible


def test_picking_the_open_tile_again_closes_only_the_details_under_it():
    shell.unpublish()
    tiles = _tiles("/market")
    under = tiles.under["/market"]
    assert _shown(under) and not _shown(tiles.under["/desk"])
    assert tiles.tiles["/market"].props["aria-pressed"] == "true"
    assert tiles.tiles["/desk"].props["aria-pressed"] == "false"
    tiles.pick("/market")
    assert not _shown(under)
    assert _shown(tiles.panel) and _texts(tiles.panel)
    tiles.pick("/market")
    assert _shown(under)


def test_a_search_narrows_the_tiles_and_puts_a_name_match_first():
    shell.unpublish()
    found = [p.route for p, _h in guide.find_pages(guide.MARKETS, " Sector ")]
    assert found[:2] == ["/sentiment/sectors", "/sentiment/rotation"]
    assert "/sentiment/rrg" in found and "/options/flow" not in found
    tiles = _tiles("/desk")
    tiles.show("sector")
    assert "/options/flow" not in tiles.found
    assert tiles.note.text == guide.pages_note("sector", len(tiles.found))
    assert tiles.picked in tiles.found


def test_a_search_with_no_match_says_so_and_recovers():
    shell.unpublish()
    tiles = _tiles("/desk")
    tiles.show("zzzz")
    assert guide.NO_PAGES in _texts(tiles.list)
    assert not _shown(tiles.panel)
    tiles.show("")
    assert _shown(tiles.panel) and len(tiles.found) == len(_all_pages())


def test_every_suggested_search_finds_a_page():
    shell.unpublish()
    for word in guide.TRIES:
        assert any(guide.find_pages(s, word) for s in guide.SECTIONS), word


def test_the_word_list_is_searched_too():
    assert guide.find_words("") == list(guide.GLOSSARY)
    assert [t for t, _d in guide.find_words("strike")] == ["Strike"]


def test_every_page_has_a_picture():
    for page in _all_pages():
        assert guide.page_icon(page.route), page.route
    assert guide.page_icon("/news/x") == frame.nav_art("Market News", "")
