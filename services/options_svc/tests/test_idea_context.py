"""The direction layers of the idea market-context check: backdrop, broad, sector."""
import copy

from services.options_svc import idea_context as C
from shared import paper_limits


def cfg(**over):
    c = copy.deepcopy(paper_limits.idea_context())
    rules = over.pop("rules", {})
    c["rules"].update(rules)
    c.update(over)
    return c


def idea(bias="bearish", vega=-0.5, symbol="SPY"):
    return {"symbol": symbol, "type": "CCS", "bias": bias, "position_vega": vega}


def rows(*verdicts):
    return {"rows": [{"key": f"k{i}", "verdict": v, "facts": []}
                     for i, v in enumerate(verdicts)]}


def fired_rules(layer):
    return [f["rule"] for f in layer["fired"]]


# ------------------------------------------------------------ helpers

def test_layers_and_rule_map_cover_all_nine_rules():
    assert C.LAYERS == ("backdrop", "broad", "sector", "board", "dealer", "flow")
    assert set(C.RULE_LAYER) == set(paper_limits.IDEA_CONTEXT_RULES)
    assert set(C.RULE_LAYER.values()) <= set(C.LAYERS)
    assert C.RULE_LAYER["flow_opposes"] == "flow"


def test_direction():
    assert C.direction(idea("bullish")) == 1
    assert C.direction(idea("bearish")) == -1
    assert C.direction(idea("neutral")) == 0
    assert C.direction({}) == 0


def test_sells_premium_none_without_vega():
    assert C.sells_premium(idea(vega=None)) is None
    assert C.sells_premium({}) is None
    assert C.sells_premium(idea(vega=-1.0)) is True
    assert C.sells_premium(idea(vega=2.0)) is False


# ------------------------------------------------------- regime_opposes

def test_regime_opposes_fires():
    ctx = {"regime_verdict": {"active": True, "allow_ccs": True, "allow_pcs": True,
                              "per_symbol": {"SPY": {"allow_ccs": False,
                                                     "allow_pcs": True}}}}
    out = C.layer_backdrop(idea("bearish"), ctx, cfg())
    assert "regime_opposes" in fired_rules(out)
    assert out["state"] == "veto"


def test_regime_opposes_global_verdict_bullish_idea():
    ctx = {"regime_verdict": {"active": True, "allow_ccs": True, "allow_pcs": False}}
    out = C.layer_backdrop(idea("bullish"), ctx, cfg())
    assert "regime_opposes" in fired_rules(out)


def test_regime_opposes_passes():
    ctx = {"regime_verdict": {"active": True, "allow_ccs": False, "allow_pcs": True}}
    out = C.layer_backdrop(idea("bullish"), ctx, cfg())
    assert out["state"] == "pass" and out["fired"] == []


def test_regime_opposes_absent_when_stale():
    ctx = {"regime_verdict": {"active": False, "allow_ccs": False, "allow_pcs": False}}
    out = C.layer_backdrop(idea("bearish", vega=None), ctx, cfg())
    assert out["state"] == "absent"
    assert C.layer_backdrop(idea("bearish", vega=None), {"regime_verdict": None},
                            cfg())["state"] == "absent"


# ------------------------------------------------- state_leans_against

def test_state_leans_against_fires():
    ctx = {"prior_state": "lack_of_bearishness", "current_state": "bullish"}
    out = C.layer_backdrop(idea("bearish"), ctx, cfg())
    assert "state_leans_against" in fired_rules(out)
    assert out["state"] == "veto"
    assert any("bullish" in f for f in out["facts"])


def test_state_leans_against_bullish_idea():
    out = C.layer_backdrop(idea("bullish"), {"prior_state": "lack_of_bullishness"},
                           cfg())
    assert "state_leans_against" in fired_rules(out)


def test_state_leans_against_passes():
    out = C.layer_backdrop(idea("bullish"), {"prior_state": "lack_of_bearishness"},
                           cfg())
    assert out["state"] == "pass" and out["fired"] == []


def test_state_leans_against_absent():
    out = C.layer_backdrop(idea("bearish", vega=None), {"prior_state": None}, cfg())
    assert out["state"] == "absent"


# ---------------------------------------------- stressed_no_short_premium

def test_stressed_no_short_premium_fires():
    for key in ("crisis", "choppy"):
        out = C.layer_backdrop(idea("neutral", vega=-1.0), {"regime_key": key}, cfg())
        assert fired_rules(out) == ["stressed_no_short_premium"]
        assert out["state"] == "veto"


def test_stressed_no_short_premium_passes():
    out = C.layer_backdrop(idea("neutral", vega=1.0), {"regime_key": "crisis"}, cfg())
    assert out["state"] == "pass"
    out = C.layer_backdrop(idea("neutral", vega=-1.0), {"regime_key": "calm"}, cfg())
    assert out["state"] == "pass"


def test_stressed_no_short_premium_absent():
    out = C.layer_backdrop(idea("neutral", vega=None), {"regime_key": "crisis"}, cfg())
    assert out["state"] == "absent"
    out = C.layer_backdrop(idea("neutral", vega=-1.0), {"regime_key": None}, cfg())
    assert out["state"] == "absent"


def test_neutral_idea_never_direction_vetoed():
    ctx = {"regime_verdict": {"active": True, "allow_ccs": False, "allow_pcs": False},
           "prior_state": "lack_of_bearishness", "market_read": rows(*["headwind"] * 7),
           "prior_up_share": 0.99}
    neutral = idea("neutral", vega=1.0)
    assert C.layer_backdrop(neutral, ctx, cfg())["state"] == "absent"
    assert C.layer_broad(neutral, ctx, cfg())["state"] == "absent"


def test_stock_momentum_tilt():
    c = cfg()
    out = C.layer_backdrop(idea("bullish"), {"stock_momentum": {"SPY": 90}}, c)
    assert out["tilts"]["stock_momentum"] == 1
    out = C.layer_backdrop(idea("bearish"), {"stock_momentum": {"SPY": 90}}, c)
    assert out["tilts"]["stock_momentum"] == -1
    out = C.layer_backdrop(idea("bearish"), {"stock_momentum": {"SPY": 10}}, c)
    assert out["tilts"]["stock_momentum"] == 1
    out = C.layer_backdrop(idea("bullish"), {"stock_momentum": {"SPY": 50}}, c)
    assert out["tilts"]["stock_momentum"] == 0
    out = C.layer_backdrop(idea("bullish"), {"stock_momentum": {}}, c)
    assert "stock_momentum" not in out["tilts"]


# --------------------------------------------------- broad_market_opposes

def test_broad_market_opposes_fires():
    ctx = {"market_read": rows("headwind", "headwind", "headwind", "headwind", "tailwind", "none")}
    out = C.layer_broad(idea("bullish"), ctx, cfg())
    assert fired_rules(out) == ["broad_market_opposes"]
    assert out["state"] == "veto"


def test_broad_market_opposes_bearish_reads_tailwinds_against():
    ctx = {"market_read": rows("tailwind", "tailwind", "tailwind", "tailwind", "neutral")}
    assert "broad_market_opposes" in fired_rules(C.layer_broad(idea("bearish"), ctx, cfg()))


def test_broad_market_opposes_passes_when_two_are_for():
    ctx = {"market_read": rows("headwind", "headwind", "headwind", "headwind", "tailwind", "tailwind")}
    out = C.layer_broad(idea("bullish"), ctx, cfg())
    assert out["state"] == "pass" and out["fired"] == []


def test_broad_market_opposes_absent():
    assert C.layer_broad(idea("bullish"), {"market_read": None}, cfg())["state"] == "absent"
    few = {"market_read": rows("headwind", "headwind", "headwind", "none", "none")}
    assert C.layer_broad(idea("bullish"), few, cfg())["state"] == "absent"


def test_broad_none_rows_count_for_neither():
    ctx = {"market_read": rows("headwind", "headwind", "none", "none", "neutral", "neutral")}
    out = C.layer_broad(idea("bullish"), ctx, cfg(broad_against_min=2))
    assert "broad_market_opposes" in fired_rules(out)
    out = C.layer_broad(idea("bullish"), ctx, cfg(broad_against_min=3))
    assert out["state"] == "pass"


# ----------------------------------------------------------- breadth_opposes

def test_breadth_opposes_fires():
    out = C.layer_broad(idea("bearish"), {"prior_up_share": 0.64}, cfg())
    assert fired_rules(out) == ["breadth_opposes"]
    assert out["facts"] == ["Breadth: 64% of NYSE volume rose yesterday"]
    out = C.layer_broad(idea("bullish"), {"prior_up_share": 0.30}, cfg())
    assert fired_rules(out) == ["breadth_opposes"]


def test_breadth_opposes_passes():
    out = C.layer_broad(idea("bearish"), {"prior_up_share": 0.50}, cfg())
    assert out["state"] == "pass" and out["fired"] == []
    out = C.layer_broad(idea("bullish"), {"prior_up_share": 0.64}, cfg())
    assert out["state"] == "pass"


def test_breadth_opposes_absent():
    assert C.layer_broad(idea("bearish"), {"prior_up_share": None}, cfg())["state"] == "absent"
    assert C.layer_broad(idea("bearish"), {"prior_up_share": float("nan")},
                         cfg())["state"] == "absent"


# ----------------------------------------------------------- sector_opposes

def sector_ctx(day=-1.2, mom=20.0, quad="lagging", name="Technology"):
    return {"sector_of": {"SPY": name, "AAPL": name},
            "sector_readings": {"Technology": {"day_pct": day, "momentum_pct": mom,
                                               "quadrant": quad}}}


def test_sector_opposes_fires_when_switched_on():
    c = cfg(rules={"sector_opposes": True})
    out = C.layer_sector(idea("bullish"), sector_ctx(), c)
    assert fired_rules(out) == ["sector_opposes"]
    assert out["state"] == "veto"


def test_switched_off_rule_fires_but_does_not_veto():
    out = C.layer_sector(idea("bullish"), sector_ctx(), cfg(rules={"sector_opposes": False}))
    assert fired_rules(out) == ["sector_opposes"]
    assert out["state"] != "veto"
    assert out["state"] == "pass"
    assert out["tilts"] == {"sector_day": -1, "sector_momentum": -1, "sector_rotation": -1}


def test_sector_opposes_passes_and_tilts():
    out = C.layer_sector(idea("bullish"), sector_ctx(day=0.8, mom=90, quad="leading"),
                         cfg(rules={"sector_opposes": True}))
    assert out["state"] == "pass" and out["fired"] == []
    assert out["tilts"] == {"sector_day": 1, "sector_momentum": 1, "sector_rotation": 1}
    out = C.layer_sector(idea("bearish"), sector_ctx(day=-0.8, mom=10, quad="weakening"), cfg())
    assert out["tilts"] == {"sector_day": 1, "sector_momentum": 1, "sector_rotation": 1}


def test_sector_opposes_absent():
    assert C.layer_sector(idea("bullish"), {}, cfg())["state"] == "absent"
    ctx = sector_ctx(day=None)
    assert C.layer_sector(idea("bullish"), ctx, cfg())["state"] == "absent"
    ctx = {"sector_of": {"SPY": "Technology"}, "sector_readings": {"Technology": None}}
    assert C.layer_sector(idea("bullish"), ctx, cfg())["state"] == "absent"
    assert C.layer_sector(idea("neutral"), sector_ctx(), cfg())["state"] == "absent"


def test_index_symbol_sector_absent():
    ctx = sector_ctx(name="INDEX")
    ctx["sector_of"]["SPY"] = "INDEX"
    assert C.layer_sector(idea("bullish"), ctx, cfg())["state"] == "absent"
    ctx["sector_of"]["SPY"] = None
    out = C.layer_sector(idea("bullish"), ctx, cfg())
    assert out["state"] == "absent" and out["tilts"] == {}


def test_layers_never_raise_on_garbage():
    for fn in (C.layer_backdrop, C.layer_broad, C.layer_sector):
        for ctx in ({}, None, {"market_read": "x", "sector_of": 3, "stock_momentum": []}):
            out = fn({"bias": "bullish"}, ctx, cfg())
            assert set(out) == {"state", "fired", "tilts", "facts"}
