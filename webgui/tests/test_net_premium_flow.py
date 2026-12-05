"""Net Premium & Flow: the options-flow views moved off Dealer Positioning onto a
menu row of their own (2026-12-05, the owner's ask).

In the app, Dealer Positioning keeps GEX, Charm, DEX and Vanna, and the new
page at ``/options/net-premium-flow`` has Net Prem, Flow and Open Interest. On
the website the new page has Net Prem and Flow (Open Interest stays private:
its wider chain costs Schwab calls). One render, ``gamma.render(family=...)``,
draws both pages, so neither can drift from the other.
"""
import contextlib

import pytest

import bus_client
from pages.options import gamma

NPF = "/options/net-premium-flow"


def _rendered(**kw):
    from nicegui import ui
    bus_client.reset()
    with ui.card() as card:
        gamma.render(**kw)
    return list(card.descendants())


def _tab_names(kids):
    """The view picker's tabs, in the order built."""
    return [e.props.get("name") for e in kids if type(e).__name__ == "Tab"
            and e.props.get("name") in gamma._VIEW_ORDER]


# ── each page names itself ───────────────────────────────────────────────────

def _labels(kids):
    return [e.text for e in kids if type(e).__name__ == "Label"]


def test_the_new_page_is_titled_net_premium_and_flow():
    """The page header names the page the rail row opened, not the page the
    views came from (it read "Dealer Positioning" on the harness, 2026-12-05)."""
    labels = _labels(_rendered(family="flow"))
    assert "Net Premium & Flow" in labels
    assert "Dealer Positioning" not in labels


def test_dealer_positioning_keeps_its_title():
    labels = _labels(_rendered())
    assert "Dealer Positioning" in labels
    assert "Net Premium & Flow" not in labels


# ── which views each page offers ─────────────────────────────────────────────

def test_dealer_positioning_keeps_the_four_greeks():
    assert gamma.view_order() == ["GEX", "Charm", "DEX", "Vanna"]
    assert gamma.view_order(public=True) == ["GEX", "Charm", "DEX", "Vanna"]


def test_the_new_page_has_net_prem_flow_and_open_interest_in_that_order():
    assert gamma.view_order(family="flow") == ["Net Prem", "Flow", "Open Interest"]


def test_the_websites_new_page_has_no_open_interest():
    assert gamma.view_order(public=True, family="flow") == ["Net Prem", "Flow"]


def test_every_view_belongs_to_exactly_one_page():
    dealer = set(gamma.view_order())
    flow = set(gamma.view_order(family="flow"))
    assert not dealer & flow
    assert dealer | flow == set(gamma._VIEW_ORDER)
    for v in gamma._VIEW_ORDER:
        assert gamma.family_of(v) == ("flow" if v in flow else "dealer"), v
    assert gamma.family_of(None) == "dealer"


def test_each_page_has_its_route():
    assert gamma.FAMILY_ROUTE == {"dealer": "/options/gamma", "flow": NPF}


# ── which tab each page opens on ─────────────────────────────────────────────

def test_the_new_page_opens_on_net_prem_or_the_tab_it_is_given():
    assert gamma.first_view(None, None, family="flow") == "Net Prem"
    assert gamma.first_view(None, "flow", family="flow") == "Flow"
    assert gamma.first_view(None, "open-interest", family="flow") == "Open Interest"


def test_a_page_ignores_a_tab_that_belongs_to_the_other_page():
    assert gamma.first_view(None, "flow") == "GEX"
    assert gamma.first_view(None, "gamma", family="flow") == "Net Prem"


def test_a_tab_is_still_found_whichever_page_owns_it():
    """``view_for_tab`` with no family searches every view: the old
    Dealer Positioning addresses use it to find where a tab went."""
    assert gamma.view_for_tab("flow") == "Flow"
    assert gamma.view_for_tab("open-interest") == "Open Interest"
    assert gamma.view_for_tab("gamma") == "GEX"
    assert gamma.view_for_tab("open-interest", public=True) is None


# ── the renders ──────────────────────────────────────────────────────────────

def test_the_dealer_page_builds_only_its_four_tabs():
    assert _tab_names(_rendered()) == ["GEX", "Charm", "DEX", "Vanna"]


def test_the_new_page_builds_its_three_tabs_and_opens_on_net_prem():
    kids = _rendered(family="flow")
    assert _tab_names(kids) == ["Net Prem", "Flow", "Open Interest"]
    tabs = [e for e in kids if type(e).__name__ == "Tabs"
            and {t.props.get("name") for t in e.descendants()
                 if type(t).__name__ == "Tab"} & {"Flow"}]
    assert tabs and tabs[0].value == "Net Prem"


def test_the_websites_pages_build_their_own_tabs():
    assert _tab_names(_rendered(public=True)) == ["GEX", "Charm", "DEX", "Vanna"]
    assert _tab_names(_rendered(public=True, family="flow")) == ["Net Prem", "Flow"]


def test_each_page_reads_its_own_tab_help():
    import page_help
    for v in gamma.view_order():
        assert page_help.subtab_help("/options/gamma", v), v
    for v in gamma.view_order(family="flow"):
        assert page_help.subtab_help(NPF, v), v
        assert not page_help.subtab_help("/options/gamma", v), v


def test_only_the_websites_flow_page_polls_net_premium():
    dealer = gamma.polled_views("$SPX", None, public=True)
    flow = gamma.polled_views("$SPX", None, public=True, family="flow")
    assert "options:net_premium" not in dealer
    assert "options:net_premium" in flow


# ── the app's routes ─────────────────────────────────────────────────────────

@contextlib.contextmanager
def _no_chrome():
    yield


def test_the_new_route_renders_the_flow_family(monkeypatch):
    import main
    got = {}
    monkeypatch.setattr(main, "_layout", lambda *a, **k: _no_chrome())
    monkeypatch.setattr(gamma, "render", lambda **kw: got.update(kw))
    main.options_net_premium_flow_page(tab="flow")
    assert got == {"family": "flow", "tab": "flow"}


def test_the_new_route_takes_only_a_tab():
    import main
    bound = {r.path: {q.name for q in r.dependant.query_params}
             for r in main.app.routes
             if getattr(r, "path", "") == NPF and hasattr(r, "dependant")}
    assert bound == {NPF: {"tab"}}


@pytest.mark.parametrize("tab", ["flow", "net-prem", "open-interest", "FLOW"])
def test_an_old_dealer_positioning_tab_address_follows_its_tab(monkeypatch, tab):
    import main
    monkeypatch.setattr(main, "_layout", lambda *a, **k: _no_chrome())
    monkeypatch.setattr(gamma, "render", lambda **kw: pytest.fail("rendered"))
    resp = main.options_gamma_page(tab=tab)
    want = gamma.tab_slug(gamma.view_for_tab(tab))
    assert resp.status_code == 308
    assert resp.headers["location"] == f"{NPF}?tab={want}"


@pytest.mark.parametrize("tab", [None, "gamma", "charm", "nonsense"])
def test_a_dealer_tab_stays_on_dealer_positioning(monkeypatch, tab):
    import main
    got = {}
    monkeypatch.setattr(main, "_layout", lambda *a, **k: _no_chrome())
    monkeypatch.setattr(gamma, "render", lambda **kw: got.update(kw))
    assert main.options_gamma_page(tab=tab) is None
    assert got == {"view": None, "tab": tab}


def test_the_new_page_has_a_guide_and_a_colour_of_its_own():
    import main
    import page_help
    assert page_help.help_md(NPF)
    assert main._TAB_COLOR[NPF] not in {
        c for r, c in main._TAB_COLOR.items() if r != NPF}


# ── the rail ─────────────────────────────────────────────────────────────────

def test_the_row_sits_directly_under_dealer_positioning():
    import frame
    markets = dict(frame.NAV_SECTIONS)["MARKETS"]
    keys = [e[1] for e in markets]
    assert keys[:2] == ["/options/gamma", NPF]
    entry = markets[1]
    assert entry[0] == "page" and entry[2] == "Net Premium & Flow"


def test_the_row_wears_the_net_premium_picture():
    import frame
    assert frame.nav_art(NPF, "x") == "img:/static/img/nav/net-premium-flow.png"


# ── the website ──────────────────────────────────────────────────────────────

def test_the_website_publishes_the_new_page_and_forwards_the_old_one():
    import live_screens
    by_slug = {s.slug: s for s in live_screens.SCREENS}
    s = by_slug["net-premium-flow"]
    assert (s.route, s.module, s.private_route) == (
        "/net-premium-flow", "options.gamma", NPF)
    assert s.kwargs == {"public": True, "family": "flow"}
    assert "net-premium" not in by_slug
    assert live_screens.RETIRED_ROUTES["/net-premium"] == "/net-premium-flow"
    assert live_screens.PUBLIC_ROUTES[NPF] == "/net-premium-flow"
    assert live_screens.PUBLIC_ROUTES["/options/gamma"] == "/gamma"
