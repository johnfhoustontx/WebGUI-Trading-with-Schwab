"""config/symbol_snapshot.toml: the Symbol Snapshot page's tunables."""
import ast
import pathlib
import sys
import tomllib

from shared import symbol_snapshot_config as cfg


def test_defaults_when_nothing_is_overridden(monkeypatch):
    monkeypatch.setattr(cfg, "load", lambda: {})
    c = cfg.config()
    assert c["scope"]["exclude"] == ["$VIX"]
    assert c["board"]["poll_sec"] == 3
    assert c["refresh"]["at"] == "06:50"
    assert c["performance"]["periods_days"] == [21, 63, 126, 252]


def test_the_shipped_file_carries_the_defaults():
    from repo_paths import SYMBOL_SNAPSHOT_TOML
    with open(SYMBOL_SNAPSHOT_TOML, "rb") as fh:
        assert tomllib.load(fh) == cfg.DEFAULTS


def test_a_bad_value_falls_back_to_the_default(monkeypatch):
    monkeypatch.setattr(cfg, "load", lambda: {
        "board": {"poll_sec": 0, "signals_shown": True},
        "refresh": {"at": "25:99", "enabled": "yes", "retry_min": -4},
        "scope": {"exclude": "VIX"},
        "performance": {"periods_days": [21, "x", -3]},
    })
    c = cfg.config()
    assert c["board"]["poll_sec"] == 3
    assert c["board"]["signals_shown"] == 3
    assert c["refresh"]["at"] == "06:50"
    assert c["refresh"]["enabled"] is True
    assert c["refresh"]["retry_min"] == 15
    assert c["scope"]["exclude"] == ["$VIX"]
    assert c["performance"]["periods_days"] == [21, 63, 126, 252]


def test_an_override_is_read(monkeypatch):
    monkeypatch.setattr(cfg, "load", lambda: {
        "board": {"poll_sec": 10}, "refresh": {"at": "05:15", "enabled": False},
        "scope": {"exclude": []}})
    c = cfg.config()
    assert c["board"]["poll_sec"] == 10
    assert c["refresh"]["at"] == "05:15"
    assert c["refresh"]["enabled"] is False
    assert c["scope"]["exclude"] == []


def test_the_result_is_a_fresh_mapping(monkeypatch):
    monkeypatch.setattr(cfg, "load", lambda: {})
    cfg.config()["scope"]["exclude"].append("X")
    assert cfg.config()["scope"]["exclude"] == ["$VIX"]


def test_held_from_matrix_keeps_order_drops_excluded_and_repeats():
    matrix = {"rows": [{"symbol": "$SPX"}, {"symbol": "$VIX"}, {"symbol": "TSLA"},
                       {"symbol": "TSLA"}, {"symbol": 7}, "junk", {}]}
    assert cfg.held_from_matrix(matrix, ["$VIX"]) == ["$SPX", "TSLA"]


def test_held_from_matrix_of_nothing_is_empty():
    assert cfg.held_from_matrix(None, []) == []
    assert cfg.held_from_matrix({"rows": "x"}, []) == []


def test_import_set_is_closed():
    """Tier 1 imports this module: stdlib, the config loader and repo_paths only."""
    tree = ast.parse(pathlib.Path(cfg.__file__).read_text(encoding="utf-8"))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            names.add(node.module)
    allowed = {"repo_paths", "shared.config_toml"}
    assert all(n in allowed or n.split(".")[0] in sys.stdlib_module_names
               for n in names), names


def test_no_setting_is_offered_that_nothing_reads():
    """``[stale]`` was two knobs no code read: the stage's age is the Desk's."""
    assert "stale" not in cfg.config()


def test_tiles_are_stocks_only_by_default_and_a_bad_list_reads_as_the_default(monkeypatch):
    monkeypatch.setattr(cfg, "load", lambda: {})
    assert cfg.config()["tiles"]["kinds"] == ["stock"]
    for bad in ("stock", [], ["stock", "bond"], [1], None):
        monkeypatch.setattr(cfg, "load", lambda bad=bad: {"tiles": {"kinds": bad}})
        assert cfg.config()["tiles"]["kinds"] == ["stock"]
    monkeypatch.setattr(cfg, "load", lambda: {"tiles": {"kinds": ["Fund", "stock", "fund"]}})
    assert cfg.config()["tiles"]["kinds"] == ["fund", "stock"]
