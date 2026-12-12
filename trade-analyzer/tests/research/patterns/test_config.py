"""The pattern pipeline's config: the file and the built-in defaults agree, and the
primary run is the one the design fixed before the first result."""
import tomllib

from repo_paths import PATTERN_LAB_TOML
from research.patterns import config


def test_defaults_equal_the_shipped_file():
    with open(PATTERN_LAB_TOML, "rb") as fh:
        assert config.DEFAULTS == tomllib.load(fh)


def test_load_returns_the_primary_run():
    cfg = config.load()
    assert cfg["stop"] == {"mode": "atr", "atr_mult": 2.0}
    assert cfg["target"] == {"mode": "r_multiple", "r_mult": 2.0}
    assert cfg["flip"]["action"] == "hold"
    assert cfg["regime"]["allowed_long"] == ["trend_up_quiet", "trend_up_volatile"]
    assert cfg["data"]["years"] == 5
    assert cfg["data"]["warmup_bars"] == 300


def test_config_hash_is_stable_and_order_free():
    a = {"x": 1, "y": {"b": 2, "a": 3}}
    b = {"y": {"a": 3, "b": 2}, "x": 1}
    assert config.config_hash(a) == config.config_hash(b)
    assert config.config_hash(a) != config.config_hash({"x": 2, "y": {"b": 2, "a": 3}})
    assert len(config.config_hash(a)) == 16
