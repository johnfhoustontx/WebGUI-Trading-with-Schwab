"""Net Premium & Flow: the options-flow views moved off Dealer Positioning onto a
menu row of their own (2026-12-05, the owner's ask).

In the app, Dealer Positioning keeps GEX, Charm, DEX and Vanna, and the new
page at ``/options/net-premium-flow`` has Net Prem, Flow and Open Interest. On
the website the new page has Net Prem and Flow (Open Interest stays private:
its wider chain costs Schwab calls). One render, ``gamma.render(family=...)``,
draws both pages, so neither can drift from the other.
"""
import asyncio
import contextlib
import datetime as dt
import re
import types
from zoneinfo import ZoneInfo

import pytest

import app_settings
import bus_client
from pages.options import gamma
from pages.options import net_prem_model as npm
from pages.options import net_prem_panel as npp

CT = ZoneInfo("America/Chicago")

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


# ── the Net Prem board's clicks (2026-12-24) ─────────────────────────────────

PICK, GROUP, DO, MODE = (npp.PICK_EVENT, npp.GROUP_EVENT, npp.DO_EVENT, "fx_net_prem_mode")


@pytest.fixture
def saved(monkeypatch):
    """The settings store in memory: ``saved`` is what the page wrote."""
    wrote = {}
    monkeypatch.setattr(app_settings, "get",
                        lambda k: wrote.get(k, app_settings.DEFAULTS.get(k)))
    monkeypatch.setattr(app_settings, "set", wrote.__setitem__)
    return wrote


def _series(minutes=30):
    t0 = int(dt.datetime(2026, 12, 23, 9, 0, tzinfo=CT).timestamp())
    return {s: [[t0 + 60 * i, (net + 100 + i / 10) * 1e6, 100e6] for i in range(minutes)]
            for s, net in (("$SPX", 40), ("SPY", 20), ("QQQ", -30), ("NVDA", 10))}


class _Page:
    """One render of the page, its events and its timers."""

    def __init__(self, **kw):
        from nicegui import context, ui
        layout = context.client.layout
        before = set(layout._event_listeners)
        with ui.card() as self.card:
            gamma.render(**{"family": "flow", **kw})
        self.kids = list(self.card.descendants())
        self.on = {e.type: e.handler for k, e in layout._event_listeners.items()
                   if k not in before}

    def send(self, event, args):
        with self.card:
            self.on[event](types.SimpleNamespace(args=args))

    def run(self, name):
        found = [t.callback for t in self.card.descendants() if type(t).__name__ == "Timer"
                 and getattr(t.callback, "__qualname__", "") == f"render.<locals>.{name}"
                 and t.callback.__module__ == gamma.__name__]
        assert len(found) == 1, name

        async def go():
            with self.card:
                got = found[0]()
                if got is not None:
                    await got
        asyncio.run(go())

    @property
    def html(self):
        return " ".join(str(getattr(e, "content", "")) for e in self.card.descendants()
                        if type(e).__name__ == "Html")

    def plotted(self):
        """The board's pressed rows, by symbol, in the panel's own order."""
        known = gamma.net_prem_symbols()
        return [known[int(i)] for i in re.findall(
            r'id="npfield-r(\d+)"[^>]*aria-pressed="true"', self.html)]


def _loaded(series=None, **kw):
    bus_client.reset()
    if series is not None:
        bus_client.bus().cache_set("cache:options:net_premium", {
            "series": series, "ts": dt.datetime.now(dt.timezone.utc).isoformat()})
    page = _Page(**kw)
    page.run("_initial_load")
    return page


def test_unread_payload_says_loading(saved):
    bus_client.reset()
    page = _Page()
    assert "Loading today" in page.html
    assert "never been published" not in page.html


def test_read_but_absent_payload_says_never_published(saved):
    page = _loaded()
    assert "Loading today" not in page.html
    assert "Net premium has never been published" in page.html


def test_the_website_says_never_published_too(saved):
    bus_client.reset()
    page = _Page(public=True)
    assert "Loading today" in page.html
    page.run("_initial_load_public")
    assert "Net premium has never been published" in page.html


def test_a_click_plots_removes_and_saves(saved):
    page = _loaded(_series())
    assert set(page.plotted()) == {"$SPX", "SPY", "QQQ"}
    page.send(PICK, "NVDA")
    assert set(page.plotted()) == {"$SPX", "SPY", "QQQ", "NVDA"}
    page.send(PICK, ["SPY"])                       # emitEvent may wrap it
    assert saved["gamma_netprem_symbols"] == ["$SPX", "QQQ", "NVDA"]
    page.send(GROUP, "megacaps")
    page.send(DO, "group")
    assert saved["gamma_netprem_symbols"] == gamma.net_prem_group_symbols("megacaps")
    page.send(DO, "clear")
    assert saved["gamma_netprem_symbols"] == [] == page.plotted()
    page.send(DO, "reset")
    assert saved["gamma_netprem_symbols"] == ["$SPX", "SPY", "QQQ"]


JUNK = ["NOPE", {}, None, ["SPY", "QQQ"], "x" * 10_000, 7, True, [], [["SPY"]]]


@pytest.mark.parametrize("junk", JUNK, ids=range(len(JUNK)))
def test_pick_ignores_unknown_payloads(saved, junk):
    page = _loaded(_series())
    before = page.html
    for event in (PICK, GROUP, DO, MODE):
        page.send(event, junk)
    assert page.html == before and saved == {}


def test_a_click_that_changes_nothing_writes_nothing(saved):
    page = _loaded(_series())
    page.send(GROUP, "all")
    page.send(MODE, "skew")
    page.send(DO, "group")                         # All is chosen: no group to plot
    page.send(DO, "reset")
    assert saved == {}


def test_a_saved_selection_over_the_limit_is_cut_and_not_rewritten(saved):
    everything = gamma.net_prem_symbols()
    saved["gamma_netprem_symbols"] = list(everything)
    page = _loaded({s: _series()["SPY"] for s in everything})
    assert len(page.plotted()) == npm.MAX_PLOTTED
    assert saved["gamma_netprem_symbols"] == everything


def test_a_damaged_saved_choice_still_opens_the_page(saved):
    saved.update(gamma_netprem_symbols=[123, None, "FB", "SPY"],
                 gamma_netprem_group=["x"], gamma_netprem_mode=5)
    assert _loaded(_series()).plotted() == ["SPY"]
    saved["gamma_netprem_symbols"] = 9
    assert _loaded(_series()).plotted() == []


def test_selection_is_per_page(saved):
    one = _loaded(_series())
    two = _Page()
    two.run("_initial_load")
    one.send(PICK, "NVDA")
    assert "NVDA" in one.plotted() and "NVDA" not in two.plotted()


def test_skew_is_the_default_on_both_origins():
    import live_screens
    screen = next(s for s in live_screens.SCREENS if s.slug == "net-premium-flow")
    assert app_settings.DEFAULTS["gamma_netprem_mode"] == "skew"
    assert screen.settings["gamma_netprem_mode"] == "skew"
    assert screen.settings["gamma_netprem_group"] == "all"


def test_a_saved_dollars_choice_still_wins(saved):
    saved["gamma_netprem_mode"] = "dollars"
    assert re.search(r'id="npfield-m-dollars" aria-pressed="true"', _loaded(_series()).html)


def test_reset_on_the_website_goes_back_to_its_pins():
    app_settings.freeze({"gamma_netprem_symbols": ["SPY", "QQQ", "BIG10"]})
    try:
        state = gamma.np_start()
        assert gamma.np_apply(state, DO, "clear") and state["sel"] == []
        assert gamma.np_apply(state, DO, "reset")
        assert set(state["sel"]) == {"SPY", "QQQ", "BIG10"}
    finally:
        app_settings.unfreeze()


def test_stale_line_updates_without_a_repaint(saved, monkeypatch):
    from nicegui import ui
    page = _loaded(_series())
    sent = []
    monkeypatch.setattr(ui, "run_javascript", sent.append)
    before = page.html
    page.run("_tick")
    assert sent == []                              # nothing wrong, nothing sent
    monkeypatch.setattr(gamma, "net_prem_trouble", lambda p, now=None: "Stale: 3 min </script>")
    page.run("_tick")
    page.run("_tick")
    assert len(sent) == 1 and "npfield-note" in sent[0] and "Stale: 3 min" in sent[0]
    assert "</script>" not in sent[0]
    assert page.html == before


def test_the_spotlight_is_remembered_between_repaints(saved, monkeypatch):
    asked = []
    monkeypatch.setattr(npm, "spotlight",
                        lambda points, sel, previous=None: asked.append(previous) or "QQQ")
    page = _loaded(_series())
    page.send(GROUP, "indices")
    assert asked[0] is None and asked[-1] == "QQQ"


def test_the_tick_boxes_are_gone(saved):
    assert not [e for e in _loaded(_series()).kids if type(e).__name__ == "Checkbox"]


# ── new data waits for a replay ──────────────────────────────────────────────

@pytest.fixture
def clock(monkeypatch):
    """The page's monotonic clock, moved by hand."""
    now = types.SimpleNamespace(t=1000.0)
    monkeypatch.setattr(gamma, "time", types.SimpleNamespace(monotonic=lambda: now.t))
    return now


def _publish(net):
    series = _series()
    series["SPY"][-1] = [series["SPY"][-1][0], net * 1e6, 100e6]
    bus_client.bus().cache_set("cache:options:net_premium", {
        "series": series, "ts": dt.datetime.now(dt.timezone.utc).isoformat()})


def test_new_data_waits_for_the_replay_and_is_painted_on_off(saved, clock):
    page = _loaded(_series())
    page.send("fx_replay", "on")
    before = page.html
    _publish(777)
    page.run("_poll")
    page.run("_tick")
    assert page.html == before
    page.send("fx_replay", "off")
    assert "$777M" in page.html


def test_a_replay_that_never_says_off_is_painted_by_the_tick(saved, clock):
    page = _loaded(_series())
    page.send("fx_replay", "on")
    _publish(777)
    page.run("_poll")
    clock.t += 21
    page.run("_tick")
    assert "$777M" in page.html


def test_a_click_during_a_replay_paints_at_once(saved, clock):
    page = _loaded(_series())
    page.send("fx_replay", "on")
    _publish(777)
    page.run("_poll")
    page.send(GROUP, "indices")
    assert "$777M" in page.html
    _publish(888)                                  # ...and the hold is over
    page.run("_poll")
    assert "$888M" in page.html


@pytest.mark.parametrize("junk", ["ON", {}, None, ["on", "on"], 1])
def test_unknown_replay_payloads_are_ignored(saved, clock, junk):
    page = _loaded(_series())
    page.send("fx_replay", junk)
    _publish(777)
    page.run("_poll")
    assert "$777M" in page.html


def test_hold_is_per_page(saved, clock):
    one = _loaded(_series())
    two = _Page()
    two.run("_initial_load")
    one.send("fx_replay", "on")
    _publish(777)
    for page in (one, two):
        page.run("_poll")
    assert "$777M" in two.html and "$777M" not in one.html


# ── the page around the panels ──────────────────────────────────────────────

def _shown(page, label):
    """Whether the control named ``label`` is there and visible."""
    return [e.visible for e in page.card.descendants()
            if getattr(e, "text", None) == label or e.props.get("label") == label]


HEAT_ONLY = ("Level movement", "Spot")


def _with_candles(monkeypatch):
    real = app_settings.get
    monkeypatch.setattr(app_settings, "get",
                        lambda k: "candle" if k == "gamma_spot_style" else real(k))


@pytest.mark.parametrize("tab", ["flow", "open-interest", "net-prem"])
def test_heatmap_controls_are_hidden_on_flow(saved, monkeypatch, tab):
    """They act on the heat map, and none of these tabs has one."""
    _with_candles(monkeypatch)
    page = _loaded(tab=tab)
    for label in HEAT_ONLY + ("Bar",):
        assert _shown(page, label) == [False], label


def test_heatmap_controls_stay_on_the_four_greek_views(saved, monkeypatch):
    _with_candles(monkeypatch)
    for tab in ("gamma", "charm", "delta", "vanna"):
        page = _loaded(family="dealer", tab=tab)
        for label in HEAT_ONLY + ("Bar",):
            assert _shown(page, label) == [True], (tab, label)


def test_the_projection_guide_is_not_on_this_page(saved):
    title = "How to read the 0-DTE close projection"
    assert not _shown(_loaded(), title)
    assert _shown(_loaded(family="dealer"), title)


def test_the_strip_has_no_session_word_on_this_page(saved):
    status = {"session": "Regular", "last_scan": "9:10 AM", "next_scan": "9:11 AM"}

    def strip(family):
        bus_client.reset()
        bus_client.bus().cache_set("cache:options:gex_status", status)
        page = _Page(family=family)
        return " ".join(str(getattr(e, "text", "") or "") for e in page.card.descendants())

    assert "Last scan 9:10 AM" in strip("flow") and "Session Regular" not in strip("flow")
    assert "Session Regular" in strip("dealer")


def _tab_of(page):
    return next(e for e in page.card.descendants() if type(e).__name__ == "Tabs").value


def _symbol_box(page):
    return next(e for e in page.card.descendants() if e.props.get("label") == "Symbol")


def test_open_flow_switches_tab_and_symbol(saved, monkeypatch):
    page = _loaded(_series())
    offered = [s for s in _symbol_box(page).options if s != _symbol_box(page).value]
    page.send("fx_net_prem_flow", offered[0])
    assert _symbol_box(page).value == offered[0] and _tab_of(page) == "Flow"


@pytest.mark.parametrize("junk", ["ZZZZ", "", None, {}, ["$SPX", "SPY"], 3, "<b>"])
def test_open_flow_refuses_a_symbol_not_on_offer(saved, junk):
    page = _loaded(_series())
    before = _symbol_box(page).value
    page.send("fx_net_prem_flow", junk)
    assert _symbol_box(page).value == before and _tab_of(page) == "Net Prem"
