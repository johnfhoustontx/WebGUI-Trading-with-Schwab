"""``shared/model_health_config.py``: defaults, the shipped file, and the
fallback for a bad value."""
import pytest

from shared import model_health_config as cfg


@pytest.fixture(autouse=True)
def _fresh():
    cfg.reset_cache()
    yield
    cfg.reset_cache()


def test_shipped_file_matches_the_defaults():
    assert cfg.enabled() is True
    assert cfg.min_days() == 20
    assert cfg.recent_sessions() == 5
    assert cfg.min_reference_sessions() == 8
    assert cfg.psi_moved() == pytest.approx(0.10)
    assert cfg.psi_shifted() == pytest.approx(0.25)
    assert cfg.bootstrap_draws() == 2000
    assert cfg.drift_permutations() == 200
    assert cfg.drift_p() == pytest.approx(0.05)


@pytest.mark.parametrize("key,bad,getter,want", [
    ("min_days", "twenty", cfg.min_days, 20),
    ("min_days", 0, cfg.min_days, 20),
    ("min_days", 2.5, cfg.min_days, 20),
    ("recent_sessions", True, cfg.recent_sessions, 5),
    ("bootstrap_draws", 5, cfg.bootstrap_draws, 2000),
    ("psi_moved", -1.0, cfg.psi_moved, 0.10),
    ("drift_permutations", 3, cfg.drift_permutations, 200),
    ("drift_p", 0.9, cfg.drift_p, 0.05),
])
def test_a_bad_value_falls_back_to_its_default(monkeypatch, key, bad, getter, want):
    monkeypatch.setattr(cfg, "load", lambda: {**cfg.DEFAULTS, key: bad})
    assert getter() == pytest.approx(want)


def test_enabled_must_be_a_bool(monkeypatch):
    monkeypatch.setattr(cfg, "load", lambda: {**cfg.DEFAULTS, "enabled": "no"})
    assert cfg.enabled() is True
    monkeypatch.setattr(cfg, "load", lambda: {**cfg.DEFAULTS, "enabled": False})
    assert cfg.enabled() is False


def test_shifted_below_moved_is_refused(monkeypatch):
    monkeypatch.setattr(cfg, "load",
                        lambda: {**cfg.DEFAULTS, "psi_moved": 0.3, "psi_shifted": 0.2})
    assert cfg.psi_shifted() >= cfg.psi_moved()


# ── [range] ────────────────────────────────────────────────────────────────
def test_shipped_range_matches_the_defaults():
    assert cfg.range_enabled() is True
    assert cfg.range_symbols() == {"SPY": "$VIX", "QQQ": "$VXN", "$SPX": "$VIX"}
    assert cfg.range_volume_from() == {"$SPX": "SPY"}
    assert cfg.range_horizons() == [30, 60, 0]
    assert (cfg.range_first(), cfg.range_last()) == (525, 870)
    assert cfg.range_step_min() == 15
    assert (cfg.range_min_train_days(), cfg.range_min_days()) == (40, 40)
    assert cfg.range_ridge() == pytest.approx(1.0)
    assert cfg.range_volume_sessions() == 20


def _with_range(monkeypatch, **over):
    rng = {**cfg.DEFAULTS["range"], **over}
    monkeypatch.setattr(cfg, "load", lambda: {**cfg.DEFAULTS, "range": rng})


def test_bad_range_values_fall_back(monkeypatch):
    _with_range(monkeypatch, horizons_min=[30, 7, -5, True, 30], first="9am", last="07:00",
                step_min=0, ridge=-1, symbols={"spy lower": "$VIX"})
    assert cfg.range_horizons() == [30]
    assert cfg.range_first() == 525
    assert cfg.range_last() == 525          # before the first: held at the first
    assert cfg.range_step_min() == 15
    assert cfg.range_ridge() == pytest.approx(1.0)
    assert cfg.range_symbols() == {"SPY": "$VIX", "QQQ": "$VXN", "$SPX": "$VIX"}


# ── [exit] ─────────────────────────────────────────────────────────────────
def test_exit_defaults():
    assert cfg.exit_enabled() is True
    assert cfg.exit_types() == ["SWING", "0DTE", "INCOME"]
    assert cfg.exit_thin_min() == 30
    assert (cfg.exit_min_train_days(), cfg.exit_min_days()) == (15, 40)
    assert cfg.exit_penalty() == pytest.approx(1.0)
    assert cfg.exit_buckets() == [-1.0, -0.5, -0.25, 0.0, 0.25]


def _with_exit(monkeypatch, **over):
    ex = {**cfg.DEFAULTS["exit"], **over}
    monkeypatch.setattr(cfg, "load", lambda: {**cfg.DEFAULTS, "exit": ex})


def test_exit_bad_values_fall_back(monkeypatch):
    _with_exit(monkeypatch, thin_min="x", buckets=[0.5, "a"], min_days=0,
               types=["SWING", 3, "bad type!"], penalty=-1, enabled="yes")
    assert cfg.exit_thin_min() == 30
    assert cfg.exit_buckets() == [-1.0, -0.5, -0.25, 0.0, 0.25]
    assert cfg.exit_min_days() == 40
    assert cfg.exit_types() == ["SWING"]
    assert cfg.exit_penalty() == pytest.approx(1.0)
    assert cfg.exit_enabled() is True


def test_exit_buckets_are_sorted_and_deduplicated(monkeypatch):
    _with_exit(monkeypatch, buckets=[0.25, -0.5, 0.25, 0.0])
    assert cfg.exit_buckets() == [-0.5, 0.0, 0.25]


def test_an_empty_volume_map_is_allowed(monkeypatch):
    _with_range(monkeypatch, volume_from={})
    assert cfg.range_volume_from() == {}


# ── [alerts] (docs/plans/2026-11-14-alert-quality-design.md) ────────────────
def _with_alerts(monkeypatch, **over):
    al = {**cfg.DEFAULTS["alerts"], **over}
    monkeypatch.setattr(cfg, "load", lambda: {**cfg.DEFAULTS, "alerts": al})


def test_alerts_defaults_and_shipped_file():
    assert cfg.alerts_enabled() is True
    assert cfg.alerts_types() == ["uoa", "big_delta", "hiro_surge", "hiro_flip",
                                  "crossover"]
    assert cfg.alerts_horizon_min() == 30
    assert (cfg.alerts_history_sessions(), cfg.alerts_min_history()) == (20, 10)
    assert cfg.alerts_min_days() == 40


def test_gamma_flip_is_known_but_not_scored_by_default():
    assert "gamma_flip" in cfg.ALERT_TYPES
    assert "gamma_flip" not in cfg.alerts_types()


def test_alert_types_drop_unknown_and_fall_back_when_empty(monkeypatch):
    _with_alerts(monkeypatch, types=["uoa", "nope", "uoa", 5, "gamma_flip"])
    assert cfg.alerts_types() == ["uoa", "gamma_flip"]
    _with_alerts(monkeypatch, types=[])
    assert cfg.alerts_types() == cfg.DEFAULTS["alerts"]["types"]
    _with_alerts(monkeypatch, types="uoa")
    assert cfg.alerts_types() == cfg.DEFAULTS["alerts"]["types"]


def test_alert_numbers_fall_back(monkeypatch):
    _with_alerts(monkeypatch, horizon_min=0, history_sessions=True, min_days=2.5,
                 enabled="yes")
    assert cfg.alerts_horizon_min() == 30
    assert cfg.alerts_history_sessions() == 20
    assert cfg.alerts_min_days() == 40
    assert cfg.alerts_enabled() is True


def test_min_history_never_above_history(monkeypatch):
    _with_alerts(monkeypatch, min_history=30, history_sessions=20)
    assert cfg.alerts_min_history() == 10
    _with_alerts(monkeypatch, min_history=5, history_sessions=8)
    assert (cfg.alerts_history_sessions(), cfg.alerts_min_history()) == (8, 5)


def test_range_live_defaults_and_shipped_file():
    assert cfg.range_live_enabled() is True
    assert cfg.range_live_max_lag_min() == 10


def test_range_live_is_off_with_the_range_forecast_and_refuses_bad_values(monkeypatch):
    _with_range(monkeypatch, enabled=False)
    assert cfg.range_live_enabled() is False
    _with_range(monkeypatch, live={"enabled": "yes", "max_lag_min": 2})
    assert cfg.range_live_enabled() is True and cfg.range_live_max_lag_min() == 10
    _with_range(monkeypatch, live={"enabled": False, "max_lag_min": 20})
    assert cfg.range_live_enabled() is False and cfg.range_live_max_lag_min() == 20
    _with_range(monkeypatch, live="x")
    assert cfg.range_live_enabled() is True


def test_replay_rule_defaults_and_bad_values(monkeypatch):
    monkeypatch.setattr(cfg, "load", lambda: {})
    assert (cfg.replay_target_frac(), cfg.replay_stop_frac()) == (0.25, 1.0)
    monkeypatch.setattr(cfg, "load", lambda: {"replay": {"target_frac": 0, "stop_frac": True}})
    assert (cfg.replay_target_frac(), cfg.replay_stop_frac()) == (0.25, 1.0)
    monkeypatch.setattr(cfg, "load", lambda: {"replay": {"target_frac": 0.4, "stop_frac": 1.5}})
    assert (cfg.replay_target_frac(), cfg.replay_stop_frac()) == (0.4, 1.5)


def test_entry_defaults_and_values(monkeypatch):
    monkeypatch.setattr(cfg, "load", lambda: {"entry": {"types": "SWING", "min_days": 5}})
    assert cfg.entry_enabled() is True and cfg.entry_ideas() is True
    assert cfg.entry_types() == ["SWING", "0DTE", "INCOME"]
    assert (cfg.entry_min_train_days(), cfg.entry_min_days()) == (15, 40)
    assert (cfg.entry_penalty(), cfg.entry_idea_target_frac()) == (1.0, 0.5)
    monkeypatch.setattr(cfg, "load", lambda: {"entry": {
        "enabled": False, "ideas": False, "types": ["SWING"], "idea_target_frac": 0.6}})
    assert cfg.entry_enabled() is False and cfg.entry_ideas() is False
    assert cfg.entry_types() == ["SWING"] and cfg.entry_idea_target_frac() == 0.6


def test_replay_first_mark_limit(monkeypatch):
    monkeypatch.setattr(cfg, "load", lambda: {})
    assert cfg.replay_first_mark_max_min() == 60
    monkeypatch.setattr(cfg, "load", lambda: {"replay": {"first_mark_max_min": 2}})
    assert cfg.replay_first_mark_max_min() == 60


def test_stated_defaults_and_values(monkeypatch):
    monkeypatch.setattr(cfg, "load", lambda: {"stated": {"min_days": 5, "enabled": "x"}})
    assert cfg.stated_enabled() is True
    assert (cfg.stated_min_train_days(), cfg.stated_min_days()) == (15, 40)
    assert cfg.stated_penalty() == 1.0
    monkeypatch.setattr(cfg, "load", lambda: {"stated": {"enabled": False, "penalty": 4}})
    assert cfg.stated_enabled() is False and cfg.stated_penalty() == 4
