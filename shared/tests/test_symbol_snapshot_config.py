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


# ── the nightly case and the logos ──────────────────────────────────────────

def test_the_case_and_logo_defaults(monkeypatch):
    monkeypatch.setattr(cfg, "load", lambda: {})
    c = cfg.config()
    assert c["case"] == {"enabled": True, "at": "16:30", "model": "sonnet",
                         "kinds": ["stock", "fund", "index"], "retries": 1,
                         "line_chars": 70, "reason_chars": 110,
                         "headlines": 6, "headline_hours": 72, "posts": 4,
                         "post_hours": 48, "timeout_sec": 240, "pause_sec": 2,
                         "plain_terms": cfg.DEFAULTS["case"]["plain_terms"]}
    assert "S&P 500" in c["case"]["plain_terms"]
    monkeypatch.setattr(cfg, "load", lambda: {"case": {"plain_terms": [7]}})
    assert cfg.config()["case"]["plain_terms"] == cfg.DEFAULTS["case"]["plain_terms"]
    monkeypatch.setattr(cfg, "load", lambda: {"case": {"plain_terms": []}})
    assert cfg.config()["case"]["plain_terms"] == []
    assert {k: v for k, v in c["logos"].items() if k != "sites"} == {
        "enabled": True, "px": 96, "pause_sec": 10}


def test_a_bad_case_value_reads_as_its_default(monkeypatch):
    monkeypatch.setattr(cfg, "load", lambda: {
        "case": {"enabled": "yes", "at": "25:00", "model": "", "kinds": ["bond"],
                 "retries": 9, "line_chars": 5, "headlines": True},
        "logos": {"enabled": 1, "px": 4000}})
    c = cfg.config()
    assert c["case"]["enabled"] is True and c["case"]["at"] == "16:30"
    assert c["case"]["model"] == "sonnet"
    assert c["case"]["kinds"] == ["stock", "fund", "index"]
    assert c["case"]["retries"] == 1 and c["case"]["line_chars"] == 70
    assert c["case"]["headlines"] == 6
    assert {k: v for k, v in c["logos"].items() if k != "sites"} == {
        "enabled": True, "px": 96, "pause_sec": 10}


def test_case_values_that_are_set_are_read(monkeypatch):
    monkeypatch.setattr(cfg, "load", lambda: {
        "case": {"enabled": False, "at": "17:15", "model": "haiku",
                 "kinds": ["stock"], "retries": 0, "pause_sec": 0},
        "logos": {"enabled": False, "px": 64}})
    c = cfg.config()
    assert c["case"]["enabled"] is False and c["case"]["at"] == "17:15"
    assert c["case"]["model"] == "haiku" and c["case"]["kinds"] == ["stock"]
    assert c["case"]["retries"] == 0 and c["case"]["pause_sec"] == 0
    assert {k: v for k, v in c["logos"].items() if k != "sites"} == {
        "enabled": False, "px": 64, "pause_sec": 10}


def test_a_logo_site_is_a_ticker_and_an_https_address(monkeypatch):
    monkeypatch.setattr(cfg, "load", lambda: {"logos": {"sites": [
        "IREN https://a.test/i.png", "CMG http://a.test/i.png", "x https://a.test/i",
        "AAL", 7, "CEG https://a.test/i.png https://b.test"]}})
    assert cfg.config()["logos"]["sites"] == {"IREN": "https://a.test/i.png"}
    monkeypatch.setattr(cfg, "load", lambda: {})
    assert len(cfg.config()["logos"]["sites"]) == len(cfg.DEFAULTS["logos"]["sites"])


def test_a_bar_length_schwab_does_not_serve_is_the_default(monkeypatch):
    for bad in (7, 20, 60, "15"):
        monkeypatch.setattr(cfg, "load", lambda b=bad: {"line": {"bar_min": b}})
        assert cfg.config()["line"]["bar_min"] == 15
