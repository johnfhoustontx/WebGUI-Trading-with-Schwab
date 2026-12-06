"""Market Dashboard: a menu row of its own, directly under the Desk (2026-12-05,
the owner's ask).

It was the first tab of Trend & Sentiment. Now it sits in the caption-less
landing block between Desk and Symbol, in the app and on the website (one frame
builds both rails), and Trend & Sentiment keeps its other six tabs in their old
order. The page itself is unchanged.
"""
import contextlib

import frame

ROUTE = "/market"


def test_the_row_sits_directly_under_the_desk():
    caption, entries = frame.NAV_SECTIONS[0]
    assert caption is None
    assert [e[1] for e in entries] == ["/desk", ROUTE, "/symbol"]
    assert entries[1] == ("page", ROUTE, "Macro Board", "dashboard")


def test_the_row_wears_the_dashboard_picture():
    """The operator's ``ic-dashboard`` from the 3D set (monitor with donut and
    bars), cut to the rail's 96 x 96 like the rest."""
    import pathlib
    assert frame.nav_art(ROUTE, "x") == "img:/static/img/nav/market-dashboard.png"
    png = pathlib.Path(frame.__file__).parent / "static/img/nav/market-dashboard.png"
    assert png.is_file()


def test_trend_and_sentiment_keeps_its_other_six_tabs_in_order():
    assert [r for r, _l, _i in frame.SENTIMENT_CHILDREN] == [
        "/sentiment", "/sentiment/bullbear", "/sentiment/sectors",
        "/sentiment/rotation", "/sentiment/rrg", "/sentiment/momentum"]


def test_the_page_has_no_tab_strip_and_a_bare_breadcrumb():
    assert frame._group_children(ROUTE) is None
    assert frame.breadcrumb_trail(ROUTE) == ["Macro Board"]


def test_the_trend_and_sentiment_row_now_opens_on_sentiment():
    group = next(e for _c, es in frame.NAV_SECTIONS for e in es
                 if e[0] == "group" and e[1] == "Trend & Sentiment")
    assert group[3][0][0] == "/sentiment"


def test_the_route_is_titled_macro_board(monkeypatch):
    """The browser title is the rail's word for the active route (UI-01: one
    name, Macro Board, where the rail said "Market Dashboard")."""
    import main
    got = {}

    @contextlib.contextmanager
    def _layout(active, *a, **k):
        got.update(active=active)
        yield

    monkeypatch.setattr(main, "_layout", _layout)
    from pages import market
    monkeypatch.setattr(market, "render", lambda *a, **k: None)
    main.market_page()
    assert got == {"active": ROUTE}
    assert main._NAV_LABEL[ROUTE] == "Macro Board"


def test_the_website_still_publishes_it_at_macro():
    import live_screens
    assert live_screens.PUBLIC_ROUTES[ROUTE] == "/macro"
