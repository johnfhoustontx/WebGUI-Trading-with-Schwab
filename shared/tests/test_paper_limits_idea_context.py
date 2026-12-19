"""shared.paper_limits.idea_context: the market-context check on trade ideas
(config/paper.toml [idea_context])."""
import pytest

from shared import paper_limits as pl

_NUMBERS = {"broad_against_min": 4, "broad_min_rows": 4, "breadth_strong": 0.60,
            "breadth_weak": 0.40, "flow_window_min": 60, "flow_veto_min": 2,
            "flow_side_share": 0.5, "momentum_low": 33.0, "momentum_high": 67.0}


def test_defaults_match_the_design():
    got = pl.idea_context()
    assert got["mode"] == "shadow"
    for key, want in _NUMBERS.items():
        assert got[key] == want, key
    assert tuple(got["rules"]) == pl.IDEA_CONTEXT_RULES
    assert got["rules"]["sector_opposes"] is False
    assert all(v is True for k, v in got["rules"].items() if k != "sector_opposes")
    assert len(pl.IDEA_CONTEXT_RULES) == 9


def test_bad_value_falls_back_alone(monkeypatch):
    monkeypatch.setattr(pl, "load", lambda: {"idea_context": {
        "breadth_strong": 2.0, "flow_veto_min": 3}})
    got = pl.idea_context()
    assert got["breadth_strong"] == 0.60
    assert got["flow_veto_min"] == 3


def test_rule_switch_must_be_bool(monkeypatch):
    monkeypatch.setattr(pl, "load", lambda: {"idea_context": {
        "rules": {"regime_opposes": "yes", "flow_opposes": False}}})
    got = pl.idea_context()
    assert got["rules"]["regime_opposes"] is True
    assert got["rules"]["flow_opposes"] is False


@pytest.mark.parametrize("mode", ["on", True, None, 3])
def test_unknown_mode_is_shadow(monkeypatch, mode):
    monkeypatch.setattr(pl, "load", lambda: {"idea_context": {"mode": mode}})
    assert pl.idea_context()["mode"] == "shadow"


def test_off_is_kept(monkeypatch):
    monkeypatch.setattr(pl, "load", lambda: {"idea_context": {"mode": "off"}})
    assert pl.idea_context()["mode"] == "off"


@pytest.mark.parametrize("key,bad", [
    ("broad_against_min", 0), ("broad_against_min", 8), ("broad_against_min", 4.5),
    ("broad_min_rows", True), ("flow_window_min", 4), ("flow_window_min", 391),
    ("flow_veto_min", 11), ("breadth_strong", 0.4), ("breadth_weak", 0.6),
    ("flow_side_share", float("nan")), ("momentum_low", 51), ("momentum_high", 49),
    ("momentum_high", "67"),
])
def test_out_of_range_reads_as_default(monkeypatch, key, bad):
    monkeypatch.setattr(pl, "load", lambda: {"idea_context": {key: bad}})
    assert pl.idea_context()[key] == _NUMBERS[key]


def test_junk_section_is_the_defaults(monkeypatch):
    monkeypatch.setattr(pl, "load", lambda: {"idea_context": "junk"})
    got = pl.idea_context()
    assert got["mode"] == "shadow" and got["rules"]["regime_opposes"] is True
    monkeypatch.setattr(pl, "load", lambda: {"idea_context": {"rules": "junk"}})
    assert pl.idea_context()["rules"]["flow_opposes"] is True
