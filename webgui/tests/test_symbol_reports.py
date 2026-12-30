"""The Symbol page's Deep Dive and AI Query, and its any-ticker bar.

The controls are the same on both origins. What a click sends is not: the app
commands ``cmd:trade``; the website writes one validated symbol on the public
report stream, under a per-visitor limit."""
import asyncio
import datetime as dt

import pytest
from nicegui import ui

import bus_client
import live_screens
import shell
from pages import symbol, symbol_reports as reports


@pytest.fixture
def published():
    shell.publish({**live_screens.PUBLIC_ROUTES, **live_screens.REPORT_ROUTES})
    reports.LIMITER._seen.clear()
    yield
    shell.unpublish()


@pytest.fixture
def sent(monkeypatch):
    out = []
    monkeypatch.setattr(bus_client, "request",
                        lambda domain, command: out.append((domain, command)))
    monkeypatch.setattr(bus_client, "read_version", lambda view: 7)
    return out


def _buttons(build):
    before = set(ui.context.client.elements)
    build()
    made = [e for key, e in ui.context.client.elements.items() if key not in before]
    return {str(e.text): e for e in made if type(e).__name__ == "Button"}, made


def _click(button):
    for listener in button._event_listeners.values():
        if listener.type == "click":
            listener.handler(None)


def test_a_report_opens_only_for_a_pending_click_whose_view_moved():
    assert reports.should_open(True, 5, 4) is True
    assert reports.should_open(True, 4, 4) is False
    assert reports.should_open(False, 9, 4) is False
    assert reports.should_open(True, None, None) is False


def test_every_report_has_its_help_and_a_symbol_route():
    for _label, cmd, view, route in reports.REPORTS:
        assert reports.HELP[cmd]
        assert view.startswith("trade:") and route.startswith("/symbol/")


def test_the_report_routes_are_served_by_the_app():
    from webgui import main
    paths = {getattr(r, "path", None) for r in main.app.routes}
    for _label, _cmd, _view, route in reports.REPORTS:
        assert route in paths, route


def test_a_board_draws_both_reports_and_a_click_asks_for_the_boards_symbol(sent):
    buttons, _made = _buttons(lambda: reports.board_actions("TSLA"))
    assert list(buttons) == ["Deep Dive", "AI Query"]
    _click(buttons["Deep Dive"])
    assert sent == [("trade", {"type": "deepdive", "args": {"symbol": "TSLA"}})]


def test_the_any_ticker_bar_asks_for_the_typed_symbol(sent):
    buttons, made = _buttons(lambda: reports.lookup(lambda: set(), lambda s: None))
    box = next(e for e in made if isinstance(e, ui.input))
    box.value = "oklo"
    _click(buttons["AI Query"])
    assert sent == [("trade", {"type": "deepdive_query", "args": {"symbol": "OKLO"}})]


def test_a_click_with_no_ticker_sends_nothing(sent, monkeypatch):
    said = []
    monkeypatch.setattr(reports.kit, "toast", lambda kind, text: said.append(text))
    buttons, _made = _buttons(lambda: reports.lookup(lambda: set(), lambda s: None))
    _click(buttons["Deep Dive"])
    assert sent == [] and said == [reports.NO_SYMBOL]


@pytest.fixture
def asked(published, monkeypatch):
    out = []
    monkeypatch.setattr(bus_client, "request_public_report", out.append)
    return out


def test_the_website_draws_the_apps_controls(published, sent):
    buttons, _made = _buttons(lambda: reports.board_actions("TSLA"))
    assert list(buttons) == ["Deep Dive", "AI Query"]
    buttons, made = _buttons(lambda: symbol.render(None))
    assert {"Deep Dive", "AI Query"} <= set(buttons)
    assert [e for e in made if isinstance(e, ui.input)]
    assert sent == []                       # a page load asks for nothing


def test_a_public_click_uses_the_public_write_and_never_the_owners(asked, sent):
    buttons, _made = _buttons(lambda: reports.board_actions("TSLA"))
    _click(buttons["Deep Dive"])
    _click(buttons["Deep Dive"])            # one of each at a time
    assert asked == ["TSLA"] and sent == []


def test_a_visitor_over_the_limit_sends_nothing(asked, monkeypatch):
    said = []
    monkeypatch.setattr(reports.kit, "toast", lambda kind, text: said.append(text))
    monkeypatch.setattr(reports, "LIMITER",
                        reports.visitor_limit.Limiter(lambda: 1))
    buttons, _made = _buttons(lambda: reports.board_actions("TSLA"))
    _click(buttons["Deep Dive"])
    _click(buttons["AI Query"])
    assert asked == ["TSLA"] and said == [reports.limit_text()]


NOW = dt.datetime(2026, 12, 29, 15, 0, tzinfo=dt.timezone.utc)


def test_only_an_answer_after_the_click_settles_it():
    at = lambda s: {"outcome": "done", "at": (NOW + dt.timedelta(seconds=s)).isoformat()}
    assert reports.answered(at(5), NOW) == "done"
    assert reports.answered(at(-5), NOW) is None
    for bad in (None, {}, {"outcome": "done", "at": "soon"}, "x"):
        assert reports.answered(bad, NOW) is None


def _drive_tick(made):
    timer = next(e for e in made if isinstance(e, ui.timer))
    asyncio.run(timer.callback())
    return timer


@pytest.mark.parametrize("outcome", ["done", "cached"])
def test_a_ready_public_report_opens_its_own_symbols_address(asked, monkeypatch, outcome):
    async def now(fn, *a):
        return fn(*a)
    monkeypatch.setattr(reports.run, "io_bound", now)
    went, before = [], set(ui.context.client.elements)
    monkeypatch.setattr(ui.navigate, "to", lambda *a, **k: went.append(a))
    later = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=1)).isoformat()
    monkeypatch.setattr(bus_client, "read",
                        lambda view: {"outcome": outcome, "at": later})
    buttons, made = _buttons(lambda: reports.board_actions("$SPX"))
    _click(buttons["AI Query"])
    timer = _drive_tick(made)
    popup = [e for key, e in ui.context.client.elements.items() if key not in before]
    frames = [e for e in popup if e.tag == "iframe"]
    assert [f.props["src"] for f in frames] == ["/ticker/deepdive-query?symbol=%24SPX"]
    assert [d.value for d in popup if isinstance(d, ui.dialog)] == [True]
    assert went == []                       # a pop-up over the page, never a new tab
    assert timer.active is False


def test_each_finished_report_keeps_a_link_that_names_its_symbol(asked, monkeypatch):
    async def now(fn, *a):
        return fn(*a)
    monkeypatch.setattr(reports.run, "io_bound", now)
    shown = []
    monkeypatch.setattr(reports, "_popup", lambda *a: shown.append(a))
    later = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=1)).isoformat()
    monkeypatch.setattr(bus_client, "read",
                        lambda view: {"outcome": "done", "at": later})
    slots = []
    real = reports._link_slots
    monkeypatch.setattr(reports, "_link_slots",
                        lambda: slots.append(real()) or slots[-1])
    buttons, made = _buttons(lambda: reports.board_actions("$SPX"))
    _click(buttons["Deep Dive"])
    _click(buttons["AI Query"])
    _drive_tick(made)
    both = [("SPX Deep Dive", "/ticker/deepdive?symbol=%24SPX"),
            ("SPX AI Query", "/ticker/deepdive-query?symbol=%24SPX")]
    assert shown == both
    links = [slots[0][cmd].default_slot.children[0]
             for cmd in ("deepdive", "deepdive_query")]
    assert [e.text for e in links] == ["→ Open SPX Deep Dive", "→ Open SPX AI Query"]
    for each in links:
        _click(each)
    assert shown == both + both             # the link opens the pop-up again
    # Two places, so the second report's link cannot replace the first's.
    assert slots[0]["deepdive"] is not slots[0]["deepdive_query"]


def test_a_refused_public_report_says_why_and_opens_nothing(asked, monkeypatch):
    async def now(fn, *a):
        return fn(*a)
    monkeypatch.setattr(reports.run, "io_bound", now)
    went, said = [], []
    monkeypatch.setattr(reports, "_popup", lambda *a: went.append(a))
    monkeypatch.setattr(reports.kit, "toast", lambda kind, text: said.append(text))
    later = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=1)).isoformat()
    monkeypatch.setattr(bus_client, "read",
                        lambda view: {"outcome": "budget", "at": later})
    buttons, made = _buttons(lambda: reports.board_actions("TSLA"))
    _click(buttons["Deep Dive"])
    _drive_tick(made)
    assert went == [] and said == [reports._pr.OUTCOME_TEXT["budget"]]


def test_the_websites_report_addresses_show_only_that_symbols_public_reports(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    import report_pages
    read = []

    def fake(view):
        read.append(view)
        return ({"symbol": "TSLA", "html": "<h1>TSLA REPORT</h1>", "markdown": "PROMPT"}
                if view == "trade:reports_pub:TSLA" else None)
    monkeypatch.setattr(bus_client, "read", fake)
    app = FastAPI()
    report_pages.register_public(app, base="/ticker")
    client = TestClient(app)
    assert "TSLA REPORT" in client.get("/ticker/deepdive?symbol=tsla").text
    assert "PROMPT" in client.get("/ticker/deepdive-query?symbol=TSLA").text
    assert "No Deep Dive" in client.get("/ticker/deepdive?symbol=NVDA").text
    del read[:]
    assert "No Deep Dive" in client.get("/ticker/deepdive?symbol=../x").text
    assert "No Deep Dive" in client.get("/ticker/deepdive").text
    assert read == []                       # a string that is no ticker names no view


def test_the_tiles_page_draws_the_any_ticker_bar_for_the_owner(sent):
    buttons, made = _buttons(lambda: symbol.render(None))
    assert "Deep Dive" in buttons and "AI Query" in buttons
    assert [e for e in made if isinstance(e, ui.input)]


def test_no_tile_text_names_the_symbol_without_its_dollar():
    assert reports.no_tile_text("$SPX").startswith("SPX has no tile")
