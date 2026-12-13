"""The pattern pipeline's config: the file and the built-in defaults agree, and the
primary run is the one the design fixed before the first result."""
import tomllib

import pytest

from repo_paths import PATTERN_LAB_TOML
from research.patterns import config, pairs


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


def test_the_hash_for_a_pattern_leaves_out_the_other_patterns(cfg):
    """Adding a pattern must not make the gate forget how an earlier one did."""
    was = config.config_hash(cfg, "bull_flag")
    cfg["pullback"]["rsi_max"] = 7.0
    assert config.config_hash(cfg, "bull_flag") == was
    del cfg["pullback"]
    assert config.config_hash(cfg, "bull_flag") == was
    cfg["bull_flag"]["max_retrace"] = 0.4
    assert config.config_hash(cfg, "bull_flag") != was


def test_the_hash_for_a_pattern_still_covers_the_shared_settings(cfg):
    was = config.config_hash(cfg, "pullback")
    cfg["regime"]["breadth_min"] = 40.0
    assert config.config_hash(cfg, "pullback") != was


def test_a_whole_number_hashes_the_same_however_it_is_written():
    assert config.config_hash({"a": {"b": 45}}) == config.config_hash({"a": {"b": 45.0}})
    assert config.config_hash({"a": [1, True]}) != config.config_hash({"a": [1, 1]})


def test_the_double_s_settings_move_only_its_own_hash(cfg):
    was = {n: config.config_hash(cfg, n) for n in pairs.halves()}
    cfg["double"]["swing_atr"] = 2.0
    moved = {n for n in was if config.config_hash(cfg, n) != was[n]}
    assert moved == {n for n, half in pairs.halves().items() if half.table == "double"}
    assert "double_bottom" in moved


@pytest.mark.parametrize("pattern, was", [
    ("bull_flag", "6d2f2b290217a020"), ("pullback", "1d9499b44b25d9ef"),
    ("double_bottom", "5e44c83ea677fd5d")])
def test_an_earlier_trial_s_fail_is_still_found_by_its_hash(pattern, was):
    """The seal knows the fail by this hash. A setting added to a shared table moves it,
    and the sealed years could then open after a lucky rerun."""
    assert config.config_hash(config.load(), pattern) == was


def test_the_short_settings_move_every_bearish_hash_and_no_bullish_one(cfg):
    was = {n: config.config_hash(cfg, n) for n in pairs.halves()}
    cfg["short"]["allowed"] = ["trend_down"]
    moved = {n for n in was if config.config_hash(cfg, n) != was[n]}
    assert moved == {n for n, half in pairs.halves().items() if half.side < 0}
    assert len(moved) >= 3


def test_the_number_of_shuffles_is_in_no_pattern_s_hash(cfg):
    """It changes what a report says and no trade."""
    was = {n: config.config_hash(cfg, n) for n in pairs.halves()}
    cfg["chance"]["shuffles"] = 3
    assert was == {n: config.config_hash(cfg, n) for n in pairs.halves()}
