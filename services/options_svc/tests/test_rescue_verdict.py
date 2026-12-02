"""Condor against butterfly (``rescue_verdict.py``): the expected result
decides, and inside the close-call margin the market read does."""
import copy

import pytest

from services.options_svc import rescue, rescue_outcome as ro, rescue_verdict as rv

SET = {"close_call_frac": 0.03, "pin_pct": 0.01, "pin_days": 10,
       "regime_confidence": 0.6, "condor_gap_widths": 1}
EXP = "2026-12-18"


def _leg(side, strike, qty=2, right="CALL"):
    return {"side": side, "right": right, "strike": strike, "expiry": EXP,
            "qty": qty, "price": 1.0}


def _menu(condor=-50.0, butterfly=-150.0, close=-400.0):
    """A 10-wide spread, two contracts: the margin is 3% of $2,000 = $60."""
    return [
        {"action": "close", "label": "Sell to close", "est_fill_legs": [], "score": 60.0,
         "outcome": {"locked": close}},
        {"action": "convert_to_butterfly", "label": "Convert to call butterfly",
         "new_width": 10.0, "score": 52.0,
         "est_fill_legs": [_leg("SELL", 430.0), _leg("BUY", 440.0)],
         "outcome": {"expected": butterfly, "zone": [[423.0, 437.0]], "expected_move": 9.2}},
        {"action": "convert_to_condor", "label": "Convert to call condor",
         "new_width": 10.0, "score": 51.0,
         "est_fill_legs": [_leg("SELL", 440.0), _leg("BUY", 450.0)],
         "outcome": {"expected": condor, "zone": [[424.0, 446.0]], "expected_move": 9.2}}]


def _judge(menu, **kw):
    return rv.judge(menu, kw.pop("hold", None), spot=kw.pop("spot", 431.0),
                    settings=SET, **kw)


ABOVE = {"flip": 425.0, "put_wall": 400.0, "call_wall": 460.0, "net_total": 5e6}
BELOW = dict(ABOVE, flip=440.0)


def test_the_higher_expected_result_is_the_pick():
    v = _judge(_menu(condor=-50.0, butterfly=-150.0))
    assert (v["pick"], v["basis"], v["action"]) == ("condor", "expected", "convert_to_condor")
    assert v["headline"] == ("The condor fits better (Convert to call condor). Its expected "
                             "result is -$50.00 against -$150.00.")
    v = _judge(_menu(condor=-150.0, butterfly=-50.0))
    assert (v["pick"], v["basis"]) == ("butterfly", "expected")


@pytest.mark.parametrize("gex, pick", [(ABOVE, "butterfly"), (BELOW, "condor")])
def test_inside_the_margin_the_market_read_decides(gex, pick):
    v = _judge(_menu(condor=-90.0, butterfly=-150.0), gex=gex)       # exactly $60 apart
    assert (v["pick"], v["basis"]) == (pick, "market")
    assert "too close to call" in v["headline"]
    # a cent past the margin, the expected result decides whatever the market says
    v = _judge(_menu(condor=-89.99, butterfly=-150.0), gex=gex)
    assert (v["pick"], v["basis"]) == ("condor", "expected")


def test_a_close_call_with_no_lean_has_no_pick():
    v = _judge(_menu(condor=-100.0, butterfly=-100.0))
    assert v["pick"] is None and v["action"] is None
    assert v["headline"] == "Too close to call, and the market read does not lean either way."
    assert "Market read: no reading." in v["reasons"]


def test_a_market_read_that_disagrees_is_said():
    v = _judge(_menu(), gex=ABOVE)
    assert v["pick"] == "condor" and v["lean"] == "butterfly"
    assert "The market read disagrees: it leans to the butterfly." in v["reasons"]
    v = _judge(_menu(), gex=BELOW)
    assert "The market read agrees." in v["reasons"]
    v = _judge(_menu(), gex=ABOVE, earnings_inside=True)
    assert v["lean"] is None and "The market read is split." in v["reasons"]


def test_no_expected_result_leaves_the_market_read():
    menu = _menu(condor=None, butterfly=None)
    v = _judge(menu, gex=BELOW)
    assert (v["pick"], v["basis"]) == ("condor", "market")
    assert "no expected result" in v["headline"]
    v = _judge(menu)
    assert v["pick"] is None and v["headline"].startswith("Not enough to judge")


def test_no_verdict_without_two_different_conversions():
    menu = _menu()
    assert _judge(menu[:2]) is None and _judge([]) is None
    same = copy.deepcopy(menu)
    same[2]["est_fill_legs"] = copy.deepcopy(same[1]["est_fill_legs"])
    assert _judge(same) is None


def test_the_expected_move_is_set_against_both_profit_ranges():
    v = _judge(_menu())
    assert ("Price is 431.00 and the expected move to expiry is ±9.20; the condor profits "
            "from 424.00 to 446.00, the butterfly profits from 423.00 to 437.00.") in v["reasons"]


def test_closing_or_holding_that_beats_both_is_said():
    v = _judge(_menu(close=20.0), hold={"expected": 30.0})
    assert any("Closing now locks in $20.00" in r for r in v["reasons"])
    assert any("Doing nothing has an expected result of $30.00" in r for r in v["reasons"])
    # by more than the margin only: the better conversion is -150, the margin 60
    v = _judge(_menu(condor=-150.0, butterfly=-300.0, close=-90.0), hold={"expected": -90.0})
    assert not any("Closing now" in r or "Doing nothing" in r for r in v["reasons"])
    v = _judge(_menu(close=-400.0), hold={"expected": -400.0})
    assert not any("Closing now" in r or "Doing nothing" in r for r in v["reasons"])


# ── the market read ──────────────────────────────────────────────────────────

def _reads(**kw):
    return rv.market_reads(body=kw.pop("body", 430.0), settings=SET, **kw)


def test_a_chain_with_no_net_gamma_is_no_dealer_reading():
    for net in (0.0, None, float("nan")):
        assert _reads(spot=431.0, gex=dict(ABOVE, call_wall=430.0, net_total=net), dte=1) == []
    assert len(_reads(spot=431.0, gex=dict(ABOVE, call_wall=430.0), dte=1)) == 2


def test_a_wall_at_the_strike_counts_only_close_to_expiry():
    gex = {"call_wall": 433.0, "net_total": 1.0}                     # 0.7% away
    assert [r["lean"] for r in _reads(gex=gex, dte=10)] == ["butterfly"]
    assert _reads(gex=gex, dte=11) == [] and _reads(gex=gex, dte=None) == []
    assert _reads(gex=dict(gex, call_wall=435.0), dte=10) == []      # 1.2% away


@pytest.mark.parametrize("state, leans", [
    ("neutral", ["butterfly"]), ("bullish", ["condor"]), ("bearish", ["condor"]),
    ("lack_of_bullishness", []), (None, [])])
def test_the_trend_counts_when_it_is_confident(state, leans):
    got = _reads(regime={"trend_state": state, "trend_confidence": 0.6})
    assert [r["lean"] for r in got] == leans
    assert _reads(regime={"trend_state": state, "trend_confidence": 0.59}) == []


def test_earnings_before_expiry_lean_to_the_condor():
    assert [r["lean"] for r in _reads(earnings_inside=True)] == ["condor"]


# ── the menu's order ─────────────────────────────────────────────────────────

def test_the_pick_moves_ahead_and_takes_the_higher_score():
    menu = _menu()
    out = rv.order(menu, _judge(menu))
    assert [(c["action"], c["score"]) for c in out] == [
        ("close", 60.0), ("convert_to_condor", 52.0), ("convert_to_butterfly", 51.0)]
    fly = _menu(condor=-150.0, butterfly=-50.0)
    assert rv.order(fly, _judge(fly)) is fly                # already ahead
    tied = _menu(condor=-100.0, butterfly=-100.0)
    assert rv.order(tied, _judge(tied)) is tied             # no pick


# ── the expected result itself ───────────────────────────────────────────────

@pytest.mark.parametrize("legs", [
    {("CALL", 420.0, EXP): 2, ("CALL", 430.0, EXP): -4, ("CALL", 440.0, EXP): 2},
    {("PUT", 420.0, EXP): 1, ("PUT", 430.0, EXP): -1, ("CALL", 435.0, EXP): -1,
     ("CALL", 445.0, EXP): 1},
    {("CALL", 430.0, EXP): 1}])
def test_the_expected_result_is_the_average_over_the_price_distribution(legs):
    import math
    from options_calculator import RISK_FREE_RATE
    spot, iv, years, n = 431.0, 0.45, 9 / 365, 40_000
    sd, drift = iv * math.sqrt(years), (RISK_FREE_RATE - iv * iv / 2) * years
    lo, step = -8.0, 16.0 / n
    total = 0.0
    for i in range(n):
        z = lo + (i + 0.5) * step
        price = spot * math.exp(drift + sd * z)
        total += ro.value_at(legs, -300.0, price) * math.exp(-z * z / 2) * step
    want = total / math.sqrt(2 * math.pi)
    got = ro.expected_result(legs, -300.0, spot=spot, iv=iv, years=years)
    assert got == pytest.approx(want, abs=0.05)
    assert ro.expected_result(legs, -300.0, spot=spot, iv=None, years=years) is None


# ── both shapes reach the menu ───────────────────────────────────────────────

def _pricer(strikes):
    def price(sym, exp, right, strike):
        if strike not in strikes:
            return None
        gap = strike - 431.0 if right == "CALL" else 431.0 - strike
        return max(0.05, 8.0 - 0.2 * gap)
    key = {f"{s:.1f}": [{}] for s in strikes}
    price.chain_for = lambda e: {"callExpDateMap": {"x": key}, "putExpDateMap": {"x": key}}
    return price


DEBIT = {"symbol": "TSLA", "strategy": "VERT_CALL_DEBIT", "long_strike": 420.0,
         "short_strike": 430.0, "expiration": EXP, "quantity": 2, "entry_credit": -5.0}
MARK = {"current_value": 4.0, "current_underlying": 431.0, "unrealized_pnl": -200.0, "dte": 9}


def test_a_debit_spread_is_offered_a_condor_one_width_out():
    cands = rescue.debit_candidates(DEBIT, MARK, _pricer({420.0, 430.0, 440.0, 450.0}))
    condor = next(c for c in cands if c["action"] == "convert_to_condor")
    assert [(l["side"], l["strike"]) for l in condor["est_fill_legs"]] == [
        ("SELL", 440.0), ("BUY", 450.0)]
    # debit 1000 less a 10-wide spread sold for 2.00, twice
    assert (condor["gross_cash"], condor["new_max_loss"]) == (400.0, 600.0)
    put = dict(DEBIT, strategy="VERT_PUT_DEBIT", long_strike=440.0)
    cands = rescue.debit_candidates(put, MARK, _pricer({410.0, 420.0, 430.0, 440.0}))
    condor = next(c for c in cands if c["action"] == "convert_to_condor")
    assert [(l["side"], l["strike"]) for l in condor["est_fill_legs"]] == [
        ("SELL", 420.0), ("BUY", 410.0)]


def test_the_condors_gap_is_the_configured_one(monkeypatch):
    two = dict(rescue._trade_mgmt.rescue_verdict(), condor_gap_widths=2)
    monkeypatch.setattr(rescue._trade_mgmt, "rescue_verdict", lambda: two)
    cands = rescue.debit_candidates(DEBIT, MARK, _pricer({420.0, 430.0, 440.0, 450.0, 460.0}))
    condor = next(c for c in cands if c["action"] == "convert_to_condor")
    assert [l["strike"] for l in condor["est_fill_legs"]] == [450.0, 460.0]


def test_a_condor_snaps_to_listed_strikes_and_keeps_the_width():
    pcs = {"symbol": "TSLA", "strategy": "PCS", "short_strike": 427.5, "long_strike": 422.5,
           "expiration": EXP, "quantity": 1, "max_loss_total": 350.0}
    strikes = {420.0 + 2.5 * i for i in range(20)}
    # the arithmetic target is 435.31 -> 435; with 435 unlisted, the nearest other
    c = rescue.build_convert_ic(pcs, MARK, _pricer(strikes - {435.0}), {})
    (sell, buy) = c["est_fill_legs"]
    assert (sell["strike"], buy["strike"]) == (437.5, 442.5)
    c = rescue.build_convert_ic(pcs, MARK, _pricer(strikes), {})
    assert c["est_fill_legs"][0]["strike"] == 435.0


@pytest.mark.parametrize("strategy, short, und, right, want", [
    ("PCS", 440.0, 431.0, "CALL", (450.0, 460.0)), ("CCS", 420.0, 431.0, "PUT", (410.0, 400.0))])
def test_a_condor_past_its_short_strike_is_not_the_butterfly(strategy, short, und, right, want):
    """Mirrored about the price, the sold strike landed back ON the short
    strike: the butterfly, offered twice under two names."""
    pos = {"symbol": "TSLA", "strategy": strategy, "short_strike": short,
           "long_strike": short - 10 if strategy == "PCS" else short + 10,
           "expiration": EXP, "quantity": 1, "max_loss_total": 700.0}
    price = _pricer({380.0 + 10 * i for i in range(12)})
    ic = rescue.build_convert_ic(pos, MARK, price, {})
    fly = rescue.build_convert_butterfly(pos, MARK, price, {})
    assert tuple(l["strike"] for l in ic["est_fill_legs"]) == want
    assert fly["est_fill_legs"][0]["strike"] == short
    assert rv.pair([ic, fly]) is not None
