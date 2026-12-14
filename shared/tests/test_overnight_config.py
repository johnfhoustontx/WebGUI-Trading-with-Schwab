"""config/overnight.toml - the overnight reading's settings."""
import pytest

from repo_paths import OVERNIGHT_TOML
from shared import overnight_config as oc


@pytest.fixture(autouse=True)
def _fresh():
    oc.reset_cache()
    yield
    oc.reset_cache()


def test_the_shipped_file_says_what_the_defaults_say():
    assert OVERNIGHT_TOML.exists()
    assert oc.load() == oc.DEFAULTS


def test_a_saved_value_is_read(monkeypatch):
    monkeypatch.setattr(oc, "load_raw", lambda: {
        "enabled": False, "stocks": ["spy", " iwm "], "range": {"nights": 30, "wide_above": 0.8}})
    got = oc.load()
    assert got["enabled"] is False
    assert got["stocks"] == ["SPY", "IWM"]
    assert got["range"]["nights"] == 30 and got["range"]["wide_above"] == 0.8
    assert got["range"]["quiet_below"] == oc.DEFAULTS["range"]["quiet_below"]


@pytest.mark.parametrize("raw", [
    {"refresh_min": 0}, {"refresh_min": "5"}, {"range": 5}, {"path": {"share": 4}},
    {"range": {"nights": 500}}, {"stocks": "SPY"}, {"stocks": ["SPY,QQQ"]},
    {"range": {"quiet_below": 0.8, "wide_above": 0.2}},
    {"range": {"nights": 8, "min_nights": 12}},
])
def test_an_unusable_value_is_the_default(monkeypatch, raw):
    monkeypatch.setattr(oc, "load_raw", lambda: raw)
    assert oc.load() == oc.DEFAULTS


def test_load_hands_out_a_mapping_the_caller_may_change():
    oc.load()["range"]["nights"] = 1
    assert oc.load()["range"]["nights"] == oc.DEFAULTS["range"]["nights"]
