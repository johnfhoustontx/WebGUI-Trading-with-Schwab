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


# ------------------------------------------------ incomplete cfg (review fix)

def test_broad_with_incomplete_cfg_is_absent_not_a_raise():
    c = cfg()
    for k in ("broad_min_rows", "broad_against_min", "breadth_strong", "breadth_weak"):
        c.pop(k)
    ctx = {"market_read": rows(*["headwind"] * 6), "prior_up_share": 0.2}
    out = C.layer_broad(idea("bullish"), ctx, c)
    assert out["state"] == "absent" and out["fired"] == []


def test_neutral_negative_vega_vetoed_in_crisis_but_no_direction_rule():
    ctx = {"regime_key": "crisis", "prior_state": "lack_of_bearishness",
           "regime_verdict": {"active": True, "allow_ccs": False, "allow_pcs": False}}
    out = C.layer_backdrop(idea("neutral", vega=-1.0), ctx, cfg())
    assert fired_rules(out) == ["stressed_no_short_premium"]
    assert out["state"] == "veto"


# ------------------------------------------------------------------- board

def brow(**over):
    r = {"symbol": "SPY", "spot": 500.0, "flip": 495.0, "gex_regime": "above",
         "trend_state": "flat", "signal": None, "call_wall": 510.0, "put_wall": 490.0}
    r.update(over)
    return r


def bctx(**over):
    return {"board": {"SPY": brow(**over)}}


def test_board_trend_opposes_fires():
    out = C.layer_board(idea("bullish"), bctx(trend_state="strong_down"), cfg())
    assert fired_rules(out) == ["board_trend_opposes"] and out["state"] == "veto"
    out = C.layer_board(idea("bearish"), bctx(trend_state="strong_up"), cfg())
    assert fired_rules(out) == ["board_trend_opposes"]


def test_board_trend_opposes_passes():
    out = C.layer_board(idea("bullish"), bctx(trend_state="strong_up"), cfg())
    assert out["state"] == "pass" and out["fired"] == []
    out = C.layer_board(idea("bullish"), bctx(trend_state="flat"), cfg())
    assert out["state"] == "pass"


def test_board_absent():
    assert C.layer_board(idea("bullish"), {"board": {}}, cfg())["state"] == "absent"
    assert C.layer_board(idea("bullish"), {}, cfg())["state"] == "absent"
    assert C.layer_board(idea("neutral"), bctx(trend_state="strong_down"),
                         cfg())["state"] == "absent"


def test_degraded_board_row_is_absent():
    ctx = bctx(gex_regime="na", trend_state="flat")
    assert C.layer_board(idea("bullish"), ctx, cfg())["state"] == "absent"
    assert C.layer_dealer(idea("bullish", vega=-1.0), ctx, cfg())["state"] == "absent"


def test_board_flow_tilt_recorded_only():
    out = C.layer_board(idea("bullish"), bctx(signal="buy"), cfg())
    assert out["tilts"] == {"board_flow": 1}
    out = C.layer_board(idea("bullish"), bctx(signal="sell"), cfg())
    assert out["tilts"] == {"board_flow": -1} and out["state"] == "pass"
    out = C.layer_board(idea("bearish"), bctx(signal="sell"), cfg())
    assert out["tilts"] == {"board_flow": 1}
    out = C.layer_board(idea("bullish"), bctx(signal=None), cfg())
    assert "board_flow" not in out["tilts"]


# ------------------------------------------------------------------ dealer

def test_short_premium_below_flip_fires():
    ctx = bctx(gex_regime="below")
    out = C.layer_dealer(idea("bearish", vega=-1.0), ctx, cfg())
    assert fired_rules(out) == ["short_premium_below_flip"] and out["state"] == "veto"
    out = C.layer_dealer(idea("neutral", vega=-1.0), ctx, cfg())
    assert fired_rules(out) == ["short_premium_below_flip"]


def test_short_premium_below_flip_passes():
    out = C.layer_dealer(idea("bearish", vega=-1.0), bctx(gex_regime="above"), cfg())
    assert out["state"] == "pass" and out["fired"] == []
    out = C.layer_dealer(idea("bullish", vega=1.0), bctx(gex_regime="below"), cfg())
    assert out["state"] == "pass" and out["fired"] == []


def test_short_premium_below_flip_absent():
    assert C.layer_dealer(idea(), {"board": {}}, cfg())["state"] == "absent"
    out = C.layer_dealer(idea(vega=None), bctx(gex_regime="below"), cfg())
    assert out["state"] == "absent"


def test_dealer_fit_tilt():
    def tilt(typ, regime):
        i = dict(idea("neutral", vega=1.0), type=typ)
        return C.layer_dealer(i, bctx(gex_regime=regime), cfg())["tilts"].get("dealer_fit")
    assert tilt("LONG_CALL", "below") == 1
    assert tilt("LONG_CALL", "above") == -1
    assert tilt("IC", "above") == 1
    assert tilt("IRON_BUTTERFLY", "below") == -1
    assert tilt("CCS", "below") is None


def test_breakeven_beyond_wall_is_a_fact_not_a_veto():
    i = dict(idea("bullish", vega=1.0), type="LONG_CALL", breakevens=[505.0, 512.0])
    out = C.layer_dealer(i, bctx(), cfg())
    assert out["state"] == "pass"
    assert any("512" in f and "call wall" in f.lower() for f in out["facts"])
    i = dict(idea("bearish", vega=1.0), type="LONG_PUT", breakevens=[495.0, 485.0])
    out = C.layer_dealer(i, bctx(), cfg())
    assert any("485" in f and "put wall" in f.lower() for f in out["facts"])
    i = dict(idea("bullish", vega=1.0), type="LONG_CALL", breakevens=[505.0])
    out = C.layer_dealer(i, bctx(), cfg())
    assert not any("wall" in f.lower() for f in out["facts"])


# -------------------------------------------------------------------- flow

def sides(aid, bought=0.0, sold=0.0, unlabelled=0.0):
    return {aid: {"poll": {"bought": bought, "sold": sold, "unlabelled": unlabelled}}}


def alert(aid, typ, side, **kw):
    return dict({"alert_id": aid, "type": typ, "side": side, "ts": 1, "symbol": "SPY"}, **kw)


def test_alert_direction_crossover():
    assert C.alert_direction(alert("a", "crossover", "calls_over"), {}, 0.5) == 1
    assert C.alert_direction(alert("a", "crossover", "puts_over"), {}, 0.5) == -1


def test_sold_put_reads_bullish():
    a = alert("a", "uoa", "put")
    assert C.alert_direction(a, sides("a", sold=90, bought=10), 0.5) == 1
    assert C.alert_direction(alert("b", "uoa", "put"), sides("b", bought=90, sold=10), 0.5) == -1
    assert C.alert_direction(alert("c", "big_delta", "call"), sides("c", bought=80, sold=20), 0.5) == 1
    assert C.alert_direction(alert("d", "uoa", "call"), sides("d", sold=80, bought=20), 0.5) == -1


def test_unlabelled_uoa_is_no_reading():
    a = alert("a", "uoa", "call")
    assert C.alert_direction(a, sides("a", unlabelled=500), 0.5) is None
    assert C.alert_direction(a, sides("a"), 0.5) is None
    assert C.alert_direction(a, {}, 0.5) is None
    # the unlabelled volume counts in the total, so a thin bought sliver is not a share
    assert C.alert_direction(a, sides("a", bought=10, unlabelled=90), 0.5) is None


def test_hiro_ignored():
    assert C.alert_direction(alert("a", "hiro_x", "to_buying"), {}, 0.5) is None
    assert C.alert_direction(alert("a", "hiro", "calls_over"), {}, 0.5) is None
    assert C.alert_direction(alert("a", "gamma_flip", "to_negative"), {}, 0.5) is None


def test_quiet_alert_ignored():
    a = alert("a", "crossover", "calls_over", quiet=True)
    assert C.alert_direction(a, {}, 0.5) is None
    assert C.alert_direction(alert("a", "crossover", "calls_over", quiet=False), {}, 0.5) == 1


def fctx(*alerts, **s):
    ss = {}
    for k, v in s.items():
        ss.update(sides(k, **v))
    return {"alerts": {"SPY": list(alerts)}, "sides": ss}


def test_flow_opposes_fires():
    ctx = fctx(alert("1", "crossover", "puts_over"), alert("2", "crossover", "puts_over"))
    out = C.layer_flow(idea("bullish"), ctx, cfg())
    assert fired_rules(out) == ["flow_opposes"] and out["state"] == "veto"
    assert out["tilts"] == {"flow_for": -1}


def test_flow_opposes_needs_none_for_and_enough_against():
    one = fctx(alert("1", "crossover", "puts_over"))
    assert C.layer_flow(idea("bullish"), one, cfg())["state"] == "pass"
    mixed = fctx(alert("1", "crossover", "puts_over"), alert("2", "crossover", "puts_over"),
                 alert("3", "crossover", "calls_over"))
    out = C.layer_flow(idea("bullish"), mixed, cfg())
    assert out["state"] == "pass" and out["fired"] == []


def test_flow_for_tilt():
    ctx = fctx(alert("1", "crossover", "calls_over"), alert("2", "crossover", "puts_over"))
    assert C.layer_flow(idea("bullish"), ctx, cfg())["tilts"] == {"flow_for": 0}
    ctx = fctx(alert("1", "crossover", "calls_over"), alert("2", "crossover", "calls_over"))
    assert C.layer_flow(idea("bullish"), ctx, cfg())["tilts"] == {"flow_for": 1}
    assert C.layer_flow(idea("bearish"), ctx, cfg())["tilts"] == {"flow_for": -1}


def test_flow_absent():
    assert C.layer_flow(idea("bullish"), {}, cfg())["state"] == "absent"
    assert C.layer_flow(idea("bullish"), {"alerts": {"SPY": []}}, cfg())["state"] == "absent"
    only_hiro = fctx(alert("1", "hiro_x", "to_buying"))
    assert C.layer_flow(idea("bullish"), only_hiro, cfg())["state"] == "absent"
    assert C.layer_flow(idea("neutral"), fctx(alert("1", "crossover", "puts_over")),
                        cfg())["state"] == "absent"


# ----------------------------------------------------------------- verdict

def test_pre_open_ctx_vetoes_nothing_but_backdrop():
    ctx = {"board": {}, "alerts": {}, "market_read": None}
    v = C.verdict(idea("bearish", vega=-1.0), dict(ctx, regime_key="crisis"), cfg())
    assert set(v["layers"]) == set(C.LAYERS)
    non_absent = {k for k, s in v["layers"].items() if s != "absent"}
    assert non_absent <= {"backdrop"}
    v = C.verdict(idea("bearish", vega=-1.0), ctx, cfg())
    assert v["vetoed"] is False and set(v["layers"].values()) == {"absent"}


def test_verdict_vetoed_only_by_switched_on_rules():
    ctx = dict(bctx(trend_state="strong_up"), sector_of={"SPY": "Technology"},
               sector_readings=sector_ctx(day=-1.0)["sector_readings"])
    off = cfg(rules={"board_trend_opposes": False, "sector_opposes": True})
    v = C.verdict(idea("bullish", vega=1.0), ctx, off)
    assert v["vetoed"] is True
    assert [f["rule"] for f in v["vetoes"]] == ["sector_opposes"]
    assert {f["rule"] for f in v["fired"]} >= {"sector_opposes"}
    off2 = cfg(rules={"board_trend_opposes": False, "sector_opposes": False})
    v = C.verdict(idea("bearish", vega=1.0), ctx, off2)
    assert v["vetoed"] is False and v["vetoes"] == []
    assert [f["rule"] for f in v["fired"]] == ["board_trend_opposes"]
    assert v["layers"]["board"] == "pass"


def test_verdict_merges_tilts_and_facts_in_layer_order():
    ctx = dict(bctx(signal="buy", gex_regime="below"),
               stock_momentum={"SPY": 90}, prior_up_share=0.5)
    v = C.verdict(idea("bullish", vega=1.0), ctx, cfg())
    assert v["tilts"]["stock_momentum"] == 1 and v["tilts"]["board_flow"] == 1
    assert v["facts"][0].startswith("SPY momentum")
    assert any(f.startswith("Breadth") for f in v["facts"])
