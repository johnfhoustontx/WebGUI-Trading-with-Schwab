"""config/gamma_heat.toml: the Dealer Positioning heatmap's tunables."""
import ast
import pathlib

from shared import gamma_heat_config as cfg


def test_defaults_when_nothing_is_overridden():
    assert cfg.balanced() == {"max_polarity": 0.15, "min_size_quantile": 0.8,
                              "max_marks": 3}


def test_the_shipped_file_carries_the_defaults():
    """The file and the built-in defaults are two copies of one set of numbers."""
    import tomllib

    from repo_paths import GAMMA_HEAT_TOML
    with open(GAMMA_HEAT_TOML, "rb") as fh:
        assert tomllib.load(fh) == cfg.DEFAULTS


def test_a_bad_value_falls_back_to_the_default(monkeypatch):
    monkeypatch.setattr(cfg, "load", lambda: {"balanced": {
        "max_polarity": "wide", "min_size_quantile": True, "max_marks": -2}})
    assert cfg.balanced() == {"max_polarity": 0.15, "min_size_quantile": 0.8,
                              "max_marks": 3}


def test_a_value_outside_its_range_falls_back(monkeypatch):
    monkeypatch.setattr(cfg, "load", lambda: {"balanced": {"max_polarity": 1.5}})
    assert cfg.balanced()["max_polarity"] == 0.15


def test_an_override_is_read(monkeypatch):
    monkeypatch.setattr(cfg, "load", lambda: {"balanced": {"max_polarity": 0.3,
                                                           "max_marks": 0}})
    assert cfg.balanced()["max_polarity"] == 0.3
    assert cfg.balanced()["max_marks"] == 0


def test_a_missing_section_is_the_defaults(monkeypatch):
    monkeypatch.setattr(cfg, "load", lambda: {})
    assert cfg.balanced() == cfg.DEFAULTS["balanced"]
    assert cfg.lock() == cfg.DEFAULTS["lock"]


def test_window_defaults():
    assert cfg.n_side() == 20 and cfg.spot_side() == 10
    assert isinstance(cfg.n_side(), int) and isinstance(cfg.spot_side(), int)


def test_the_spot_window_is_never_wider_than_the_display_window(monkeypatch):
    """The spot frame cannot show strikes the display window does not hold."""
    monkeypatch.setattr(cfg, "load", lambda: {"window": {"n_side": 12, "spot_side": 30}})
    assert cfg.n_side() == 12 and cfg.spot_side() == 12


def test_a_spot_window_of_zero_is_allowed_and_means_off(monkeypatch):
    monkeypatch.setattr(cfg, "load", lambda: {"window": {"spot_side": 0}})
    assert cfg.spot_side() == 0


def test_bad_window_values_fall_back(monkeypatch):
    monkeypatch.setattr(cfg, "load", lambda: {"window": {"n_side": 1, "spot_side": -3}})
    assert cfg.n_side() == 20 and cfg.spot_side() == 10
    monkeypatch.setattr(cfg, "load", lambda: {"window": {"n_side": True, "spot_side": "x"}})
    assert cfg.n_side() == 20 and cfg.spot_side() == 10


def test_change_window_default_and_overrides(monkeypatch):
    assert cfg.change_window_min() == 30 and isinstance(cfg.change_window_min(), int)
    monkeypatch.setattr(cfg, "load", lambda: {"show": {"change_window_min": 15}})
    assert cfg.change_window_min() == 15
    for bad in (0, -5, 1000, True, "soon"):
        monkeypatch.setattr(cfg, "load", lambda bad=bad: {"show": {"change_window_min": bad}})
        assert cfg.change_window_min() == 30, bad


def test_lock_defaults():
    assert cfg.lock() == {"minutes": 60, "quantile": 0.95, "headroom": 1.5}
    assert isinstance(cfg.lock()["minutes"], int)


def test_lock_overrides_are_read_and_bad_ones_fall_back(monkeypatch):
    monkeypatch.setattr(cfg, "load", lambda: {"lock": {
        "minutes": 30, "quantile": 0.2, "headroom": 0.5}})
    # 30 minutes is allowed; a quantile under one half and a headroom under 1
    # are not, and each falls back to its own default.
    assert cfg.lock() == {"minutes": 30, "quantile": 0.95, "headroom": 1.5}


def test_contour_defaults():
    assert cfg.contours() == {"steps": 3, "min_columns": 3, "max_points": 6000}


def test_contour_overrides_are_read_and_bad_ones_fall_back(monkeypatch):
    monkeypatch.setattr(cfg, "load", lambda: {"contours": {
        "steps": 2, "min_columns": 0, "max_points": 50}})
    # Two steps and no speck floor are allowed; a budget too small to draw one
    # useful line is not.
    assert cfg.contours() == {"steps": 2, "min_columns": 0, "max_points": 6000}
    monkeypatch.setattr(cfg, "load", lambda: {"contours": {
        "steps": 9, "min_columns": "3", "max_points": True}})
    assert cfg.contours() == {"steps": 3, "min_columns": 3, "max_points": 6000}


def test_the_wells_height_scale(monkeypatch):
    assert cfg.well_height() == "root"
    monkeypatch.setattr(cfg, "load", lambda: {"well": {"height": "linear"}})
    assert cfg.well_height() == "linear"
    for bad in ("log", 2, True, None):
        monkeypatch.setattr(cfg, "load", lambda bad=bad: {"well": {"height": bad}})
        assert cfg.well_height() == "root"
    monkeypatch.setattr(cfg, "load", lambda: {"well": 5})
    assert cfg.well_height() == "root"


def test_smooth_defaults_and_overrides(monkeypatch):
    """The widths of the Medium strength: minutes along time, strikes across."""
    assert cfg.smooth() == {"minutes": 3.0, "strikes": 0.8}
    monkeypatch.setattr(cfg, "load", lambda: {"smooth": {"minutes": 5, "strikes": 0}})
    assert cfg.smooth() == {"minutes": 5.0, "strikes": 0.0}
    # A negative width, one far past what a session holds, and a word each fall
    # back to their own default.
    monkeypatch.setattr(cfg, "load", lambda: {"smooth": {"minutes": -1, "strikes": 99}})
    assert cfg.smooth() == {"minutes": 3.0, "strikes": 0.8}
    monkeypatch.setattr(cfg, "load", lambda: {"smooth": {"minutes": "x", "strikes": True}})
    assert cfg.smooth() == {"minutes": 3.0, "strikes": 0.8}
    monkeypatch.setattr(cfg, "load", lambda: {"smooth": "x"})
    assert cfg.smooth() == {"minutes": 3.0, "strikes": 0.8}


def test_ridge_defaults_and_overrides(monkeypatch):
    assert cfg.ridge() == {"every_min": 30, "overlap": 2.0, "height": "root"}
    monkeypatch.setattr(cfg, "load", lambda: {"ridge": {
        "every_min": 15, "overlap": 1.5, "height": "linear"}})
    assert cfg.ridge() == {"every_min": 15, "overlap": 1.5, "height": "linear"}
    # A spacing under five minutes, an overlap of nothing and an unknown scale
    # each fall back to their own default.
    monkeypatch.setattr(cfg, "load", lambda: {"ridge": {
        "every_min": 1, "overlap": 0, "height": "log"}})
    assert cfg.ridge() == {"every_min": 30, "overlap": 2.0, "height": "root"}
    monkeypatch.setattr(cfg, "load", lambda: {"ridge": "x"})
    assert cfg.ridge() == {"every_min": 30, "overlap": 2.0, "height": "root"}


def test_forward_defaults():
    assert cfg.forward() == {"enabled": True, "step_min": 5}


def test_forward_refuses_a_bad_step(monkeypatch):
    for bad in (0, 31, True, "5", -5):
        monkeypatch.setattr(cfg, "load", lambda b=bad: {"forward": {"step_min": b}})
        assert cfg.forward()["step_min"] == 5
    monkeypatch.setattr(cfg, "load", lambda: {"forward": {"step_min": 15}})
    assert cfg.forward()["step_min"] == 15


def test_forward_enabled_must_be_a_bool(monkeypatch):
    """A 1 or a "yes" is not a switch: anything but a real bool is the default."""
    for junk in (1, 0, "false", None):
        monkeypatch.setattr(cfg, "load", lambda j=junk: {"forward": {"enabled": j}})
        assert cfg.forward()["enabled"] is True
    monkeypatch.setattr(cfg, "load", lambda: {"forward": {"enabled": False}})
    assert cfg.forward()["enabled"] is False
    monkeypatch.setattr(cfg, "load", lambda: {"forward": "off"})
    assert cfg.forward() == {"enabled": True, "step_min": 5}


def test_heat_share_default_and_overrides(monkeypatch):
    assert cfg.heat_share() == 0.75
    monkeypatch.setattr(cfg, "load", lambda: {"layout": {"heat_share": 0.6}})
    assert cfg.heat_share() == 0.6
    for bad in (0.2, 0.95, "wide", True):
        monkeypatch.setattr(cfg, "load", lambda bad=bad: {"layout": {"heat_share": bad}})
        assert cfg.heat_share() == 0.75


def test_it_imports_only_the_config_loader_and_the_paths():
    """Tier 1 imports this module, so its import set is pinned (CLAUDE.md, the
    Tier-1 allow-list): stdlib, shared.config_toml and repo_paths."""
    tree = ast.parse(pathlib.Path(cfg.__file__).read_text(encoding="utf-8"))
    mods = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            mods.add(node.module)
    assert mods == {"repo_paths", "shared.config_toml"}


def test_the_open_interest_tab_shows_every_expiry_except_for_the_listed_symbols():
    out = cfg.open_interest()
    assert out["limited_symbols"] == ("$SPX",)
    assert (out["expiries"], out["refresh_min"], out["retry_min"]) == (12, 120, 10)


def test_the_limited_symbols_are_read_upper_case_and_a_bad_list_falls_back(monkeypatch):
    monkeypatch.setattr(cfg, "load", lambda: {"open_interest": {
        "limited_symbols": [" $spx ", "$ndx", ""], "retry_min": 30}})
    out = cfg.open_interest()
    assert out["limited_symbols"] == ("$SPX", "$NDX") and out["retry_min"] == 30
    monkeypatch.setattr(cfg, "load", lambda: {"open_interest": {
        "limited_symbols": [], "retry_min": 0}})
    assert cfg.open_interest()["limited_symbols"] == ()      # none limited
    assert cfg.open_interest()["retry_min"] == 10
    for bad in ("$SPX", [1, 2], None):
        monkeypatch.setattr(cfg, "load", lambda bad=bad: {"open_interest": {
            "limited_symbols": bad}})
        assert cfg.open_interest()["limited_symbols"] == ("$SPX",)


def test_the_heatmaps_blend(monkeypatch):
    """How neighbouring cells blend: the look that shipped, or the exact one."""
    assert cfg.blend() == "fast"
    monkeypatch.setattr(cfg, "load", lambda: {"plot": {"blend": "best"}})
    assert cfg.blend() == "best"
    for bad in ("sharp", 7, True, None):
        monkeypatch.setattr(cfg, "load", lambda bad=bad: {"plot": {"blend": bad}})
        assert cfg.blend() == "fast"
    monkeypatch.setattr(cfg, "load", lambda: {"plot": 5})
    assert cfg.blend() == "fast"
