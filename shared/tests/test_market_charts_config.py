"""config/market_charts.toml - the TradingView chart in a Macro Board tile's hover."""
import pytest

from shared import market_charts_config as mc


@pytest.fixture(autouse=True)
def _fresh():
    mc.reset_cache()
    yield
    mc.reset_cache()


def _with(monkeypatch, raw):
    """Patch the RAW loader, so a test proves the value is read, not merely equal."""
    monkeypatch.setattr(mc, "load_raw", lambda: raw)


def test_defaults_when_file_missing(monkeypatch):
    _with(monkeypatch, {})
    got = mc.load()
    assert got["hover_delay_ms"] == 500
    assert got["interval"] == "5"
    assert got["theme"] == "dark"
    assert got["enabled"] is True
    assert got["symbols"] == {}


@pytest.mark.parametrize("raw, key, want", [
    ({"hover_delay_ms": -3}, "hover_delay_ms", 500),
    ({"hover_delay_ms": 99999}, "hover_delay_ms", 500),
    ({"hover_delay_ms": "200"}, "hover_delay_ms", 500),
    ({"hover_delay_ms": 0}, "hover_delay_ms", 0),
    ({"hover_delay_ms": 1200}, "hover_delay_ms", 1200),
    ({"theme": "neon"}, "theme", "dark"),
    ({"theme": "light"}, "theme", "light"),
    ({"interval": ""}, "interval", "5"),
    ({"interval": "7"}, "interval", "5"),
    ({"interval": 15}, "interval", "5"),
    ({"interval": "60"}, "interval", "60"),
    ({"enabled": False}, "enabled", False),
    ({"enabled": "no"}, "enabled", True),
    ({"timezone": ""}, "timezone", "America/Chicago"),
    ({"timezone": "Europe/London"}, "timezone", "Europe/London"),
])
def test_bad_values_fall_back(monkeypatch, raw, key, want):
    _with(monkeypatch, raw)
    assert mc.load()[key] == want


def test_symbols_keep_only_strings(monkeypatch):
    _with(monkeypatch, {"symbols": {"VIX": "CBOE:VIX", "X": 3, "Put/Call": ""}})
    assert mc.load()["symbols"] == {"VIX": "CBOE:VIX", "Put/Call": ""}


def test_symbols_not_a_table_maps_nothing(monkeypatch):
    _with(monkeypatch, {"symbols": ["VIX"]})
    assert mc.load()["symbols"] == {}


def test_load_returns_a_fresh_mapping(monkeypatch):
    _with(monkeypatch, {"symbols": {"VIX": "CBOE:VIX"}})
    mc.load()["symbols"]["Z"] = "A:B"
    assert mc.load()["symbols"] == {"VIX": "CBOE:VIX"}


def test_shipped_file_maps_the_index_and_futures_tiles():
    syms = mc.load()["symbols"]
    for key in ("VIX", "SPX", "NDX", "/ES", "/NQ", "/YM", "/RTY", "$DXY"):
        assert syms.get(key), key
    for key in ("$ADVN-$DECN", "Put/Call", "Net Prem", "BIG10"):
        assert syms.get(key) == "", key
    assert syms["$DXY"] == "TVC:DXY"


def test_link_only_keeps_only_nonempty_strings(monkeypatch):
    _with(monkeypatch, {"link_only": ["VIX", " /ES ", "", 3, None]})
    assert mc.load()["link_only"] == ["VIX", "/ES"]


@pytest.mark.parametrize("raw", [{}, {"link_only": "VIX"}, {"link_only": {"a": 1}}])
def test_link_only_defaults_empty(monkeypatch, raw):
    _with(monkeypatch, raw)
    assert mc.load()["link_only"] == []
