"""The vetted shadow picker: drop what the market contradicts, pick with the
hourly's own rules."""
import copy

from services.options_svc import idea_context, idea_shadow, idea_vetted as V, trade_idea
from shared import paper_limits

GRADES = ("Strong", "Good")


def cfg():
    return copy.deepcopy(paper_limits.idea_context())


def idea(i, symbol="SPY", bias="bullish", score=80.0, grade="Strong", strike=500.0):
    return {"id": i, "symbol": symbol, "type": "PCS" if bias == "bullish" else "CCS",
            "bias": bias, "score": score, "grade": grade, "position_vega": -0.5,
            "max_loss": 100.0, "expiration": "2026-12-24",
            "legs": [{"side": "short", "kind": "put", "strike": strike, "qty": 1}]}


# bearish ideas are vetoed, bullish ones pass
CTX = {"regime_verdict": {"active": True, "allow_ccs": False, "allow_pcs": True,
                          "per_symbol": {}}}


def run(ideas, state=None, ctx=CTX, posted=None):
    hourly, _ = trade_idea.pick_within_risk(ideas, posted, grades=GRADES, max_risk=500)
    return hourly, V.decide(ideas, hourly, posted, state or V.day_state(None, "2026-12-19"),
                            ctx, cfg(), grades=GRADES, max_risk=500)


def test_no_veto_means_same_as_hourly():
    ideas = [idea("a", score=90), idea("b", symbol="QQQ", score=70, strike=400.0)]
    hourly, out = run(ideas)
    assert out["pick"] is hourly and out["pick"]["id"] == "a"
    assert out["reason"] == "same as hourly"
    assert out["candidates"] == 2 and out["kept"] == 2
    assert out["pick_verdict"]["vetoed"] is False


def test_vetoed_hourly_gives_next_unvetoed():
    ideas = [idea("a", bias="bearish", score=95), idea("b", score=70, strike=400.0)]
    hourly, out = run(ideas)
    assert hourly["id"] == "a"
    assert out["pick"]["id"] == "b"
    assert out["reason"] == "differs"
    assert out["hourly_verdict"]["vetoed"] is True
    assert out["kept"] == 1
    assert out["veto_counts"]["regime_opposes"] == 1
    assert out["fired_counts"]["regime_opposes"] == 1


def test_counts_cover_every_rule():
    _, out = run([idea("a")])
    assert set(out["veto_counts"]) == set(paper_limits.IDEA_CONTEXT_RULES)
    assert set(out["fired_counts"]) == set(paper_limits.IDEA_CONTEXT_RULES)
    assert all(v == 0 for v in out["veto_counts"].values())


def test_all_vetoed():
    ideas = [idea("a", bias="bearish"), idea("b", bias="bearish", symbol="QQQ", strike=400.0)]
    hourly, out = run(ideas)
    assert hourly is not None
    assert out["pick"] is None and out["reason"] == "all vetoed"
    assert out["kept"] == 0 and out["candidates"] == 2
    assert out["pick_verdict"] is None


def test_nothing_eligible():
    hourly, out = run([])
    assert hourly is None and out["pick"] is None
    assert out["reason"] == "nothing eligible"
    assert out["hourly_verdict"] is None and out["candidates"] == 0


def test_same_alternative_not_rebooked():
    ideas = [idea("a", bias="bearish", score=95), idea("b", score=70, strike=400.0)]
    state = V.day_state(None, "2026-12-19")
    _, first = run(ideas, state)
    assert first["pick"]["id"] == "b"
    state = V.record(state, first["pick"])
    assert idea_shadow.trade_key(first["pick"]) in state["keys"]
    _, second = run(ideas, state)
    assert second["pick"] is None and second["reason"] == "already booked"
    assert second["kept"] == 0


def test_hourly_pick_is_never_excluded_by_done():
    """Slot 1 books X as the alternative; slot 2 the hourly itself picks X (Y is
    posted) and X passes: same as hourly, nothing to book, no unvetted W."""
    y = idea("y", symbol="IWM", bias="bearish", score=95, strike=200.0)
    x = idea("x", symbol="QQQ", score=80, strike=400.0)
    w = idea("w", symbol="DIA", score=60, strike=300.0)
    ideas = [y, x, w]
    state = V.day_state(None, "2026-12-19")
    hourly1, first = run(ideas, state)
    assert hourly1["id"] == "y" and first["reason"] == "differs"
    assert first["pick"]["id"] == "x"
    state = V.record(state, first["pick"])
    # Y is now posted, so the hourly's pick is X
    hourly2, second = run(ideas, state, posted={"symbols": ["IWM"]})
    assert hourly2["id"] == "x"
    assert second["reason"] == "same as hourly"
    assert second["pick"] is hourly2


def test_unvetoed_hourly_swap_pick_is_kept(monkeypatch):
    """The hourly sets aside its over-cap first choice F for a same-symbol S that
    fits. F is vetoed, S is not: S passed every rule, so it IS the vetted pick."""
    real = idea_context.verdict

    def only_f_vetoed(i, ctx, cfg):
        return dict(real(i, {}, cfg), vetoed=i["id"] == "f")
    monkeypatch.setattr(idea_context, "verdict", only_f_vetoed)
    f = idea("f", symbol="SPY", score=95, strike=500.0)
    f["max_loss"] = 900.0
    g = idea("g", symbol="QQQ", score=90, strike=400.0)
    s = idea("s", symbol="SPY", score=70, strike=501.0)
    hourly, out = run([f, g, s])
    assert hourly["id"] == "s"
    assert out["pick"] is hourly and out["reason"] == "same as hourly"
    assert out["hourly_verdict"]["vetoed"] is False


def test_all_vetoed_still_all_vetoed_with_done_state():
    ideas = [idea("a", bias="bearish")]
    state = V.record(V.day_state(None, "2026-12-19"), idea("zz", symbol="QQQ", strike=1.0))
    _, out = run(ideas, state)
    assert out["reason"] == "all vetoed"


def test_order_unchanged_tilts_ignored():
    hi_tilt = idea("a", score=60, strike=500.0)
    lo_tilt = idea("b", symbol="QQQ", score=90, strike=400.0)
    ctx = dict(CTX, stock_momentum={"SPY": 99.0, "QQQ": 1.0})
    hourly, out = run([hi_tilt, lo_tilt], ctx=ctx)
    assert hourly["id"] == "b" and out["pick"]["id"] == "b"
    assert out["reason"] == "same as hourly"


def test_day_state_resets_on_new_day():
    s = V.day_state({"date": "2026-12-18", "keys": ["x"]}, "2026-12-19")
    assert s == {"date": "2026-12-19", "keys": []}
    s = V.day_state({"date": "2026-12-19", "keys": ["x"]}, "2026-12-19")
    assert s["keys"] == ["x"]
    assert V.day_state("junk", "2026-12-19")["keys"] == []


def test_record_adds_key_without_mutating():
    s = V.day_state(None, "2026-12-19")
    s2 = V.record(s, idea("a"))
    assert s["keys"] == [] and len(s2["keys"]) == 1
    assert V.record(s2, idea("a"))["keys"] == s2["keys"]
