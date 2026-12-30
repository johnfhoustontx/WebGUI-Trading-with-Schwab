"""The Symbol board's links open each page ON the board's symbol.

A link that lands on the general page makes the reader find the symbol again.
Each target takes a one-shot hand-off (``handoff.send_symbol_to``), as Dealer
Positioning always has."""
import inspect

import pytest

from pages import address, news, symbol
from pages.options import flow, flow_alerts_picks as picks, handoff, scanner


@pytest.fixture(autouse=True)
def _clean_stash():
    for key in list(handoff._pending_symbol):
        handoff._pending_symbol.pop(key)
    yield
    for key in list(handoff._pending_symbol):
        handoff._pending_symbol.pop(key)


def test_a_handed_symbol_is_taken_once_and_only_by_its_own_page():
    handoff.set_pending_symbol("/options/flow", "TSLA")
    assert handoff.take_pending_symbol("/news") is None
    assert handoff.take_pending_symbol("/options/flow") == "TSLA"
    assert handoff.take_pending_symbol("/options/flow") is None      # one shot


def test_a_string_that_is_not_a_ticker_is_never_handed_on():
    handoff.set_pending_symbol("/news", "../x")
    assert handoff.take_pending_symbol("/news") is None
    handoff.set_pending_symbol("/news", "$spx")
    assert handoff.take_pending_symbol("/news") == "$SPX"


@pytest.mark.parametrize("route", ["/options/scanner", "/options/flow", "/news"])
def test_each_board_link_hands_the_boards_symbol_to_its_page(route, monkeypatch):
    went = []
    monkeypatch.setattr(handoff._shell, "can_navigate", lambda r: True)
    monkeypatch.setattr(handoff._shell, "navigate_to", went.append)
    symbol._open(route, "NVDA")()
    assert went == [route]
    assert handoff.take_pending_symbol(route) == "NVDA"


def test_dealer_positioning_still_takes_its_own_hand_off(monkeypatch):
    sent = []
    monkeypatch.setattr(symbol._handoff, "send_to_gamma", sent.append)
    symbol._open("/options/gamma", "NVDA")()
    assert sent == ["NVDA"]


def test_the_strategy_finder_takes_its_own_hand_off(monkeypatch):
    sent = []
    monkeypatch.setattr(symbol._handoff, "send_to_swing", sent.append)
    symbol._open(symbol.FINDER_ROUTE, "NVDA")()
    assert sent == ["NVDA"]


def test_nothing_is_stashed_for_a_page_this_origin_does_not_serve(monkeypatch):
    went = []
    monkeypatch.setattr(handoff._shell, "can_navigate", lambda r: False)
    monkeypatch.setattr(handoff._shell, "navigate_to", went.append)
    handoff.send_symbol_to("/news", "NVDA")
    assert went == [] and handoff.take_pending_symbol("/news") is None


# ── the website: the symbol rides in the address ────────────────────────────

@pytest.mark.parametrize("route,want", [
    ("/options/scanner", "/signals?symbol=%24SPX"),
    ("/options/flow", "/flow?symbol=%24SPX"),
    ("/news", "/news?symbol=%24SPX"),
    ("/options/swing", "/finder?symbol=%24SPX")])
def test_a_public_link_carries_the_symbol_and_stashes_nothing(route, want, monkeypatch):
    """The stash is one value for the process: on the website one visitor's
    click would move the next visitor's page."""
    import live_screens
    from nicegui import ui
    monkeypatch.setattr(handoff._shell, "_ORIGIN",
                        {"public": True, "routes": dict(live_screens.PUBLIC_ROUTES)})
    went = []
    monkeypatch.setattr(ui.navigate, "to", lambda t, new_tab=False: went.append(t))
    symbol._open(route, "$SPX")()
    assert went == [want]
    assert handoff._pending_symbol == {} and handoff._pending["swing"] is None


def test_a_public_page_reads_its_own_request_through_the_allow_list(monkeypatch):
    from types import SimpleNamespace as NS
    monkeypatch.setattr(handoff._shell, "is_public", lambda: True)

    def page(raw):
        ctx = NS(client=NS(request=NS(query_params={"symbol": raw} if raw else {})))
        monkeypatch.setattr(address, "context", ctx)
        return handoff.take_pending_symbol("/options/flow")
    assert page("nvda") == "NVDA"
    assert page("../x") is None and page(None) is None
    handoff._pending_symbol["/options/flow"] = "TSLA"
    assert page(None) is None               # never the shared stash


# ── what each page does with it ─────────────────────────────────────────────

def test_flow_alerts_opens_on_the_handed_symbol():
    from pages.options import flow_alerts_model as model
    from test_flow_alerts_model import HALF, raw
    day = model.day_of({"date": HALF.isoformat()})
    cols = model.columns_of(day)
    got = model.alerts_of([raw("uoa", when="10:00", symbol="NVDA"),
                           raw("uoa", when="10:01", symbol="TSLA"),
                           raw("uoa", when="10:02", symbol="TSLA")], day)
    p = picks.start(None, symbol="NVDA")
    picks.settle(p, [], cols)               # the first paint: nothing read yet
    assert p["symbol"] is None
    picks.settle(p, got, cols)              # the alerts arrive
    assert p["symbol"] == "NVDA" and p["shown"] == "NVDA"
    p["symbol"] = "TSLA"                    # the reader picks another
    picks.settle(p, got, cols)
    assert p["symbol"] == "TSLA"            # a hand-off is used once
    q = picks.start(None, symbol="AMD")     # no alerts in the handed symbol
    picks.settle(q, got, cols)
    assert q["symbol"] is None and q["handed"] is None
    assert picks.start(None)["handed"] is None
    src = inspect.getsource(flow.render)
    assert 'take_pending_symbol("/options/flow")' in src


def test_headlines_open_filtered_to_the_handed_symbol():
    src = inspect.getsource(news.render)
    assert 'take_pending_symbol("/news")' in src
    assert "symbol=" in src.split("build_board(", 1)[1].split(")", 1)[0]


def test_option_signals_keeps_only_the_handed_symbols_rows():
    rows = [{"symbol": "NVDA", "id": 1}, {"symbol": "TSLA", "id": 2},
            {"symbol": "NVDA", "id": 3}]
    assert [r["id"] for r in scanner.only_symbol(rows, "NVDA")] == [1, 3]
    assert scanner.only_symbol(rows, None) is rows          # no filter: untouched
    assert scanner.only_symbol(rows, "AMD") == []
    src = inspect.getsource(scanner.render)
    assert 'take_pending_symbol("/options/scanner")' in src


def test_option_signals_says_it_is_filtered_and_offers_the_way_out():
    """A filter the reader did not set must be visible and removable."""
    assert scanner.only_symbol_label("$SPX") == "Showing SPX only"
    src = inspect.getsource(scanner.render)
    assert "SHOW_ALL" in src and scanner.SHOW_ALL == "Show every symbol"
