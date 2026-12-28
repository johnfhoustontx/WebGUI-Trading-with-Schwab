"""The Symbol page's Deep Dive and AI Query, and its any-ticker bar.

The owner's only: a report spends Schwab calls, so nothing here is built on
the public origin, and a click there sends nothing."""
import pytest
from nicegui import ui

import bus_client
import live_screens
import shell
from pages import symbol, symbol_reports as reports


@pytest.fixture
def published():
    shell.publish(live_screens.PUBLIC_ROUTES)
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


def test_a_tab_opens_only_for_a_pending_click_whose_view_moved():
    assert reports.should_open_tab(True, 5, 4) is True
    assert reports.should_open_tab(True, 4, 4) is False
    assert reports.should_open_tab(False, 9, 4) is False
    assert reports.should_open_tab(True, None, None) is False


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


def test_nothing_is_built_on_the_public_origin(published, sent):
    assert reports.board_actions("TSLA") is None
    assert reports.lookup(lambda: set(), lambda s: None) is None
    buttons, made = _buttons(lambda: symbol.render("TSLA"))
    assert "Deep Dive" not in buttons and "AI Query" not in buttons
    buttons, made = _buttons(lambda: symbol.render(None))
    assert "Deep Dive" not in buttons
    assert not [e for e in made if isinstance(e, ui.input)]
    assert sent == []


def test_the_tiles_page_draws_the_any_ticker_bar_for_the_owner(sent):
    buttons, made = _buttons(lambda: symbol.render(None))
    assert "Deep Dive" in buttons and "AI Query" in buttons
    assert [e for e in made if isinstance(e, ui.input)]


def test_no_tile_text_names_the_symbol_without_its_dollar():
    assert reports.no_tile_text("$SPX").startswith("SPX has no tile")
