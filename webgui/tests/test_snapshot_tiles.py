"""The Symbol Snapshot's tile grid, and the page that holds it and the board."""
import ast

import pytest
import inspect

from pages import snapshot_tiles as tiles
from pages import symbol, tile_line

MATRIX = {"rows": [{"symbol": "TSLA", "spot": 393.0, "day_pct": 1.0},
                   {"symbol": "$SPX", "spot": 6000.0, "day_pct": -0.4},
                   {"symbol": "$VIX", "spot": 14.0},
                   {"symbol": "NVDA"}, {"symbol": "TSLA"}]}
TILES = {"symbols": [
    {"symbol": "NVDA", "name": "NVIDIA Corporation", "kind": "stock",
     "sector": "Information Technology", "industry": "Semiconductors"},
    {"symbol": "TSLA", "name": "Tesla, Inc.", "kind": "stock",
     "sector": "Consumer Discretionary", "industry": "Automobiles"},
    {"symbol": "$SPX", "name": "S&P 500 Index", "kind": "index",
     "sector": None, "industry": None}]}
QUOTES = {"quotes": {"TSLA": {"last": 393.52, "change": 4.18, "change_pct": 1.07},
                     "$SPX": {"last": 5990.0, "change": -24.0, "change_pct": -0.4}}}


def _rows(tiles_view=TILES, quotes=QUOTES, matrix=MATRIX, exclude=("$VIX",)):
    return tiles.rows(tiles_view, quotes, matrix, list(exclude))


def test_one_tile_per_held_symbol_in_the_matrix_order():
    assert [r["symbol"] for r in _rows()] == ["TSLA", "$SPX", "NVDA"]


def test_a_tile_carries_its_name_price_and_change():
    tsla = _rows()[0]
    assert tsla == {"symbol": "TSLA", "display": "TSLA", "name": "Tesla, Inc.",
                    "price": "$393.52", "change": "+4.18",
                    "change_pct": "+1.07%", "tone": "pos", "logo": False,
                    "line": tile_line.Lines(None).of("TSLA")}


def test_an_index_shows_without_its_dollar_and_falls_in_red():
    spx = _rows()[1]
    assert spx["symbol"] == "$SPX" and spx["display"] == "SPX"
    assert spx["price"] == "$5,990.00" and spx["change_pct"] == "-0.40%"
    assert spx["tone"] == "neg" and spx["change"] == "-24.00"


def test_a_tile_with_no_quote_still_appears():
    nvda = _rows()[2]
    assert nvda["name"] == "NVIDIA Corporation"
    assert nvda["price"] == "No reading" and nvda["change_pct"] == "" \
        and nvda["tone"] == "flat"


def test_the_matrix_price_stands_in_when_the_quote_view_is_cold():
    tsla = _rows(quotes=None)[0]
    assert tsla["price"] == "$393.00" and tsla["change_pct"] == "+1.00%"


def test_a_symbol_with_no_stored_profile_is_still_a_tile():
    rows = _rows(tiles_view=None)
    assert [r["symbol"] for r in rows] == ["TSLA", "$SPX", "NVDA"]
    assert rows[0]["name"] == ""


def test_nothing_held_is_no_tiles_and_bad_views_never_raise():
    assert _rows(matrix=None) == []
    assert tiles.rows("x", ["y"], {"rows": "z"}, None) == []
    assert _rows(quotes={"quotes": {"TSLA": {"last": float("nan")}}})[0]["price"] == "$393.00"


# ── the page ────────────────────────────────────────────────────────────────

SOURCE = inspect.getsource(symbol)


def _calls(source):
    names = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call):
            f = node.func
            names.add(f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", ""))
    return names


def test_the_page_sends_no_command_and_reads_no_book():
    calls = _calls(SOURCE)
    assert not calls & {"request", "enqueue", "request_public_gamma", "xadd"}
    for banned in ("options:dossier", "dossier_view", "options:paper", "position_rows",
                   "may_enqueue", "news_view"):
        assert banned not in SOURCE, banned


def test_board_address_follows_the_origin(monkeypatch):
    monkeypatch.setattr(symbol._shell, "route_for", lambda route: route)
    assert symbol.board_src("TSLA") == "/symbol/board?symbol=TSLA"
    assert symbol.board_src("$SPX") == "/symbol/board?symbol=%24SPX"
    monkeypatch.setattr(symbol._shell, "route_for",
                        lambda route: {"/symbol": "/ticker"}.get(route))
    assert symbol.board_src("TSLA") == "/ticker/board?symbol=TSLA"


def test_the_links_row_is_the_same_on_both_origins(monkeypatch):
    import live_screens
    want = ["Dealer Positioning", "Option Signals", "Flow Alerts", "Headlines",
            "Strategy Finder"]
    assert [label for label, _ in symbol.board_links()] == want
    monkeypatch.setattr(symbol._shell, "_ORIGIN",
                        {"public": True, "routes": dict(live_screens.PUBLIC_ROUTES)})
    assert [label for label, _ in symbol.board_links()] == want


def test_a_link_this_process_cannot_follow_is_not_offered(monkeypatch):
    monkeypatch.setattr(symbol._shell, "is_public", lambda: False)
    monkeypatch.setattr(symbol._shell, "can_navigate",
                        lambda route: route != "/news")
    assert "Headlines" not in [label for label, _ in symbol.board_links()]


def test_the_page_states():
    assert symbol.page_state(None) == ("tiles", None)
    assert symbol.page_state("") == ("tiles", None)
    assert symbol.page_state("tsla") == ("board", "TSLA")
    assert symbol.page_state("spx") == ("board", "$SPX")
    for bad in ("../etc", "X" * 200, "TS LA", "<script>"):
        assert symbol.page_state(bad) == ("not_covered", None)


def test_a_ticker_the_app_does_not_hold_is_not_covered_once_the_held_set_is_known():
    held = ["TSLA", "$SPX"]
    assert symbol.page_state("tsla", held) == ("board", "TSLA")
    assert symbol.page_state("spx", held) == ("board", "$SPX")
    assert symbol.page_state("ZZZZ", held) == ("not_covered", None)
    # A cold feed knows no held set: the board itself then says what it can.
    assert symbol.page_state("ZZZZ", None) == ("board", "ZZZZ")
    assert symbol.page_state("ZZZZ", []) == ("board", "ZZZZ")


@pytest.mark.parametrize("address", [None, "TSLA", "ZZZZ", "TS LA"])
def test_the_build_itself_reads_no_payload_on_the_event_loop(monkeypatch, address):
    """A payload read (the matrix is hundreds of KB) belongs on a timer through
    ``run.io_bound``, never inside ``render``, which blocks the loop for every
    other tab. Version probes are cheap and stay."""
    import bus_client
    reads = []
    for name in ("read", "read_full", "read_gated", "read_shared"):
        monkeypatch.setattr(bus_client, name,
                            lambda *a, n=name, **k: reads.append(n))
    symbol.render(address)
    assert reads == []


def test_a_price_tick_updates_the_tiles_in_place():
    """Rebuilding the grid every few seconds resends every tile and can eat a
    click; a moved price changes two labels."""
    from nicegui import ui
    with ui.column():
        grid = symbol._Tiles()
    rows = _rows()
    grid.paint(rows)
    before = dict(grid.cards)
    moved = [dict(r) for r in rows]
    moved[0].update(price="$400.00", change="-4.04", change_pct="-1.00%", tone="neg")
    grid.paint(moved)
    assert grid.cards == before and list(grid.cards) == ["TSLA", "$SPX", "NVDA"]
    part = grid.parts["TSLA"]
    assert [part[k].text for k in ("price", "arrow", "change", "change_pct")] == [
        "$400.00", "▼", "-4.04", "-1.00%"]
    assert symbol.TXT_NEG in part["move"].classes
    assert symbol.TXT_POS not in part["move"].classes
    grid.paint(moved[:2])                       # the held set changed: rebuild
    assert list(grid.cards) == ["TSLA", "$SPX"] and grid.cards["TSLA"] is not before["TSLA"]


# ── which kinds get a tile ──────────────────────────────────────────────────

_MIXED_MATRIX = {"rows": [{"symbol": s} for s in
                          ("TSLA", "SPY", "$SPX", "/ES", "NVDA", "PLTR", "$NDX")]}
_MIXED_TILES = {"symbols": [
    {"symbol": "TSLA", "name": "Tesla, Inc.", "kind": "stock"},
    {"symbol": "SPY", "name": "SPDR S&P 500 ETF Trust", "kind": "fund"},
    {"symbol": "$SPX", "name": "S&P 500 Index", "kind": "index"},
    {"symbol": "/ES", "name": "E-mini S&P 500", "kind": "future"},
    {"symbol": "NVDA", "name": "NVIDIA Corporation", "kind": "stock"}]}


def _shown(kinds, tiles_view=_MIXED_TILES):
    return [r["symbol"] for r in tiles.rows(tiles_view, {}, _MIXED_MATRIX, [], kinds)]


def test_only_stocks_get_a_tile_when_the_setting_says_stocks():
    """No fund, no index, no future. PLTR has no stored kind yet, so nothing
    says it is a stock: it waits. $NDX and a future are known by their names."""
    assert _shown(["stock"]) == ["TSLA", "NVDA"]


def test_the_setting_can_bring_a_kind_back():
    assert _shown(["stock", "fund"]) == ["TSLA", "SPY", "NVDA"]
    assert _shown(["index"]) == ["$SPX", "$NDX"]            # by its name alone
    assert _shown(["future"]) == ["/ES"]
    assert _shown(None) == ["TSLA", "SPY", "$SPX", "/ES", "NVDA", "PLTR", "$NDX"]


def test_with_no_stored_kinds_an_index_and_a_future_are_still_left_out():
    assert _shown(["stock"], tiles_view=None) == []
    assert _shown(["stock", "fund", "index", "future"], tiles_view=None) == [
        "$SPX", "/ES", "$NDX"]


def test_the_page_asks_for_the_configured_kinds(monkeypatch):
    seen = {}
    monkeypatch.setattr(symbol._cfg, "config", lambda: {
        "scope": {"exclude": ["$VIX"]}, "tiles": {"kinds": ["stock"]}})
    monkeypatch.setattr(symbol.bus_client, "read", lambda view: {"view": view})
    monkeypatch.setattr(symbol.bus_client, "read_shared", lambda view: None)
    monkeypatch.setattr(symbol._tiles, "rows", lambda *a, **k: seen.update(
        args=a, kwargs=k) or [])
    symbol._read_tiles()
    assert seen["args"][3] == ["$VIX"] and seen["args"][4] == ["stock"]
    assert seen["kwargs"] == {"logos": {"view": "trade:symbol_logos"}, "lines": None}


# ── the logo ────────────────────────────────────────────────

def test_a_logo_list_that_is_not_a_list_marks_no_tile():
    for bad in (None, {}, {"symbols": "TSLA"}, ["TSLA"]):
        assert not any(r["logo"] for r in tiles.rows(
            TILES, QUOTES, MATRIX, ["$VIX"], logos=bad))


def test_a_new_logo_redraws_the_grid_and_a_price_or_a_line_does_not():
    row = _rows()[0]
    fixed = symbol._Tiles._split([row])[0]
    for moving in ({"price": "$2.00"}, {"change": "+9.00"}, {"line": {"svg": "x"}}):
        assert symbol._Tiles._split([dict(row, **moving)])[0] == fixed
        assert symbol._Tiles._split([dict(row, **moving)])[1] != \
            symbol._Tiles._split([row])[1]
    assert symbol._Tiles._split([dict(row, logo=True)])[0] != fixed


def test_a_symbol_with_no_logo_shows_its_first_letters():
    from nicegui import ui
    with ui.column():
        grid = symbol._Tiles()
    before = set(ui.context.client.elements)
    grid.paint([_rows()[0]])
    texts = [getattr(e, "text", None) for k, e in ui.context.client.elements.items()
             if k not in before]
    assert "TS" in texts


def test_the_logo_address_is_this_process_own_and_encodes_the_symbol(monkeypatch):
    monkeypatch.setattr(symbol._shell, "route_for", lambda route: "/ticker")
    assert symbol.logo_src("BRK.B") == "/ticker/logo?symbol=BRK.B"
    monkeypatch.setattr(symbol._shell, "route_for", lambda route: None)
    assert symbol.logo_src("TSLA") == "/symbol/logo?symbol=TSLA"


# ── the pre-market and post-market move (the board's wording) ───────────────

def test_the_extended_move_names_its_session():
    assert tiles.ext_move({"ext": {"session": "pre", "pct": -1.2}}) == (
        "Pre-market -1.20%", "neg")
    assert tiles.ext_move({"ext": {"session": "post", "pct": 0.31}}) == (
        "Post-market +0.31%", "pos")
    for ext in ({}, {"ext": None}, {"ext": {"session": "night", "pct": 1.0}},
                {"ext": {"session": "pre", "pct": None}}, {"ext": "pre"}):
        assert tiles.ext_move(ext) == ("", "flat"), ext
