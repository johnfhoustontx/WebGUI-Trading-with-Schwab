"""One symbol universe, read by all three tiers."""
import pytest

from shared import symbols


@pytest.fixture(autouse=True)
def _fresh():
    symbols.reset_cache()
    yield
    symbols.reset_cache()


EXPECTED_COLLECTION = [
    "$SPX", "$VIX", "SPY", "QQQ", "$NDX",
    "IWM", "DIA",
    "XLB", "XLC", "XLE", "XLF", "XLI", "XLK", "XLP", "XLRE", "XLU", "XLV", "XLY",
    "NVDA", "MSFT", "GOOGL", "AMZN", "META", "AAPL", "TSLA", "AVGO", "PLTR", "AMD",
]
EXPECTED_BIG10 = ("NVDA", "MSFT", "GOOGL", "AMZN", "META",
                  "AAPL", "TSLA", "AVGO", "PLTR", "AMD")


def test_collection_matches_the_pre_extraction_list_exactly():
    """Order matters as much as membership - this list is fetched in order every
    minute and its size is a Schwab API-budget decision."""
    assert symbols.collection_base() == EXPECTED_COLLECTION


def test_big10_is_a_tuple_in_basket_order():
    assert symbols.big10() == EXPECTED_BIG10


def test_netprem_groups_keep_shape_and_display_order():
    groups = symbols.netprem_groups()
    assert [g["key"] for g in groups] == ["indices", "sectors", "megacaps"]
    assert groups[0]["label"] == "Indices & Broad"
    for g in groups:
        assert isinstance(g["symbols"], tuple), "consumers index and compare tuples"


def test_megacap_display_order_differs_from_the_basket_order():
    """Deliberate, and easy to 'tidy' away: the group is display order, the
    basket is composition order. Same members, different sequence."""
    mega = next(g for g in symbols.netprem_groups() if g["key"] == "megacaps")
    assert set(mega["symbols"]) == set(symbols.big10())
    assert mega["symbols"] != symbols.big10()


def test_collection_dedups_while_preserving_order(monkeypatch):
    """A symbol listed in two sections would otherwise be fetched twice a minute."""
    monkeypatch.setattr(symbols, "load", lambda: {"collection": {
        "base": ["SPY", "QQQ"], "broad": ["SPY", "IWM"],
        "sectors": ["QQQ", "XLK"], "megacaps": ["AMD"]}})
    assert symbols.collection_base() == ["SPY", "QQQ", "IWM", "XLK", "AMD"]


def test_a_junk_section_falls_back_to_defaults(monkeypatch):
    monkeypatch.setattr(symbols, "load",
                        lambda: {"collection": {"base": "not-a-list"}})
    assert symbols.collection_base()[0] == "$SPX"


def test_a_non_string_entry_rejects_the_whole_list(monkeypatch):
    """Half-applying a malformed list would silently drop symbols from collection."""
    monkeypatch.setattr(symbols, "load",
                        lambda: {"baskets": {"big10": ["NVDA", 7, None]}})
    assert symbols.big10() == EXPECTED_BIG10


def test_a_malformed_group_is_dropped_not_fatal(monkeypatch):
    monkeypatch.setattr(symbols, "load", lambda: {"netprem_groups": [
        {"key": "ok", "label": "OK", "symbols": ["SPY"]},
        {"key": "broken"},
    ]})
    assert [g["key"] for g in symbols.netprem_groups()] == ["ok"]


# --- every tier resolves the same thing -------------------------------------

def test_tier2_net_premium_reads_the_config():
    from services.options_svc import net_premium

    assert net_premium.GROUPS == symbols.netprem_groups()
    assert net_premium.BASKETS["BIG10"] == symbols.big10()


def test_tier2_market_svc_basket_matches():
    """market_svc/symbols.py carried its own BIG10 copy under a comment saying it
    must match net_premium's 'by design'. Both now read one file."""
    from services.market_svc import symbols as msym

    tile = next(e for e in msym.symbol_map() if e["display"] == "BIG10")
    assert tile["basket"] == symbols.big10()


def test_all_three_copies_agree(monkeypatch):
    """The discriminating test. The four literals were equal before this change
    too - tests pinned them. Move the config and require every tier to follow."""
    import importlib

    from services.options_svc import net_premium

    monkeypatch.setattr(symbols, "netprem_groups",
                        lambda: ({"key": "z", "label": "Z", "symbols": ("SPY",)},))
    try:
        importlib.reload(net_premium)
        assert [g["key"] for g in net_premium.GROUPS] == ["z"], \
            "options_svc/net_premium.py is not reading config/symbols.toml"
    finally:
        monkeypatch.undo()
        importlib.reload(net_premium)


# --- the ticker allow-list (clean_symbol) -------------------------------------
# Shared by the Symbol page and the options service's ``dossier`` command, whose
# result becomes part of a Redis KEY NAME. The accept list is every real symbol
# SHAPE the app handles (measured 2026-09-18 across config/, the watchlist
# workbook and the code): plain equities, a class share, the $-indices including
# digits and the ``.X`` breadth suffix, and the 8-character ceiling.

@pytest.mark.parametrize("raw", [
    "MU", "A", "GOOGL", "XLRE", "BIG10", "BRK.B",
    "$SPX", "$NDX", "$VIX", "$VIX1D", "$VIX9D", "$VIX3M",
    "$NYA50R", "$SPXA50R", "$NYHGH.X", "$VIX.X",
])
def test_clean_symbol_accepts_every_real_symbol_shape(raw):
    assert symbols.clean_symbol(raw) == raw


@pytest.mark.parametrize("raw", [
    ".", "..", "../../etc", "MU NVDA", "mu nvda", "cache:options:gamma",
    "MU:X", "BRK/B", "/ES", "/NQ", "/CL", "/ES/../x", "/ESX", "//ES", "", "   ", None, "ABCDEFGHI", "$SPXA50RX",
    "1ABC", "BRK-B", "M\tU", "M*",
])
def test_clean_symbol_rejects_everything_else(raw):
    assert symbols.clean_symbol(raw) is None


def test_clean_symbol_normalises_case_and_whitespace():
    assert symbols.clean_symbol(" mu ") == "MU"
    assert symbols.clean_symbol("$spx") == "$SPX"


def test_clean_symbol_refuses_futures_by_default():
    assert symbols.clean_symbol("/ES") is None
    assert symbols.clean_symbol("/nq") is None


def test_clean_symbol_accepts_only_listed_futures_when_asked():
    assert symbols.clean_symbol("/ES", futures=True) == "/ES"
    assert symbols.clean_symbol(" /nq ", futures=True) == "/NQ"
    assert symbols.clean_symbol("/es", futures=True) == "/ES"
    for bad in ("/CL", "/ES/../x", "/ESX", "//ES", "/"):
        assert symbols.clean_symbol(bad, futures=True) is None
    assert symbols.clean_symbol("mu", futures=True) == "MU"


def test_futures_gamma_symbols_default():
    assert symbols.futures_gamma_symbols() == ("/ES", "/NQ")


def test_futures_gamma_symbols_follow_the_config(monkeypatch):
    monkeypatch.setattr(symbols, "load",
                        lambda: {"futures": {"gamma_symbols": ["/ES"]}})
    assert symbols.futures_gamma_symbols() == ("/ES",)
    assert symbols.clean_symbol("/NQ", futures=True) is None


@pytest.mark.parametrize("bad", ["/ES", [1], ["ES"], ["/ES/x"], []])
def test_futures_gamma_symbols_bad_value_is_the_default(monkeypatch, bad):
    monkeypatch.setattr(symbols, "load",
                        lambda: {"futures": {"gamma_symbols": bad}})
    assert symbols.futures_gamma_symbols() == ("/ES", "/NQ")


# --- plain index names on screen, Schwab's $ name behind it ------------------
# Screens show SPX; Schwab is asked for $SPX. A plain index typed in a symbol
# box reaches the services as the index; a stock and a future are untouched.

@pytest.mark.parametrize("typed, sent", [
    ("SPX", "$SPX"), ("spx", "$SPX"), (" ndx ", "$NDX"), ("VIX", "$VIX"),
    ("VIX1D", "$VIX1D"), ("$SPX", "$SPX"), ("SPY", "SPY"), ("MU", "MU"),
])
def test_clean_symbol_maps_a_plain_index_to_its_schwab_name(typed, sent):
    assert symbols.clean_symbol(typed) == sent


def test_clean_symbol_leaves_a_future_its_slash():
    assert symbols.clean_symbol("/ES", futures=True) == "/ES"


def test_schwab_symbol_only_adds_a_dollar_to_a_listed_index():
    assert symbols.schwab_symbol("SPX") == "$SPX"
    assert symbols.schwab_symbol("$SPX") == "$SPX"
    assert symbols.schwab_symbol("/ES") == "/ES"
    assert symbols.schwab_symbol("SPY") == "SPY"
    assert symbols.schwab_symbol("TICK") == "TICK"      # not listed: a stock name
    assert symbols.schwab_symbol(None) is None


@pytest.mark.parametrize("sym, shown", [
    ("$SPX", "SPX"), ("$VIX1D", "VIX1D"), ("$NYHGH.X", "NYHGH.X"),
    ("SPY", "SPY"), ("/ES", "/ES"), ("$", "$"), ("$5", "$5"), ("", ""), (None, None),
])
def test_display_symbol_drops_only_an_index_dollar(sym, shown):
    assert symbols.display_symbol(sym) == shown


def test_schwab_indices_follow_the_config(monkeypatch):
    monkeypatch.setattr(symbols, "load",
                        lambda: {"indices": {"schwab_indices": ["$SPX"]}})
    assert symbols.schwab_symbol("NDX") == "NDX"
    assert symbols.schwab_symbol("SPX") == "$SPX"


@pytest.mark.parametrize("bad", ["$SPX", ["SPX"], [1], [], ["$SPX", "/ES"]])
def test_schwab_indices_bad_value_is_the_default(monkeypatch, bad):
    monkeypatch.setattr(symbols, "load",
                        lambda: {"indices": {"schwab_indices": bad}})
    assert symbols.schwab_indices() == frozenset(
        symbols.DEFAULTS["indices"]["schwab_indices"])


def test_the_shipped_index_list_matches_the_defaults():
    symbols.reset_cache()
    assert symbols.schwab_indices() == frozenset(
        symbols.DEFAULTS["indices"]["schwab_indices"])
