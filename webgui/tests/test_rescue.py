"""Tests for the Rescue page pure display builders.

The advisory/candidate computation lives in ``services/options_svc``; this page
is a Tier-3 reader, so only its pure transforms (heat coloring, at-risk row
filtering, cash text, candidate cards, summary line) are exercised here. The
module must import without a NiceGUI app context.
"""
from pages.options.theme import NEG_HEX, POS_HEX  # noqa: F401
from pages.options import rescue


def test_heat_color_zones():
    # <25 green, 25-50 amber, 50-75 orange, >=75 red
    assert rescue.heat_color(10) == rescue.HEAT_GREEN
    assert rescue.heat_color(30) == rescue.HEAT_AMBER
    assert rescue.heat_color(60) == rescue.HEAT_ORANGE
    assert rescue.heat_color(90) == rescue.HEAT_RED
    # boundaries
    assert rescue.heat_color(25) == rescue.HEAT_AMBER
    assert rescue.heat_color(50) == rescue.HEAT_ORANGE
    assert rescue.heat_color(75) == rescue.HEAT_RED
    # missing / non-numeric -> green (heat 0 default)
    assert rescue.heat_color(None) == rescue.HEAT_GREEN


def test_heat_bg_and_border_classes():
    from pages.options import theme
    # Deep Slate badge tokens: <25 green · 25-50 amber · >=50 red ("red if >=50").
    assert rescue.heat_bg_class(80) == theme.BADGE_NEG
    assert rescue.heat_bg_class(60) == theme.BADGE_NEG
    assert rescue.heat_bg_class(40) == theme.BADGE_WARN
    assert rescue.heat_bg_class(10) == theme.BADGE_POS
    assert rescue.heat_bg_class(None) == theme.BADGE_POS   # missing -> green
    # The row-border tint (separate helper) is unchanged.
    assert rescue.heat_border_class(80) == f"border-l-4 border-[{NEG_HEX}] bg-[{NEG_HEX}]/[.13]"
    assert rescue.heat_border_class(None) == ""   # missing -> no tint


def test_cash_class_maps_sign():
    assert rescue.cash_class(5) == f"text-[{POS_HEX}]"
    assert rescue.cash_class(-5) == f"text-[{NEG_HEX}]"
    assert rescue.cash_class(0) == "text-[#9e9e9e]"


def _paper_view():
    return {
        "positions": [
            {
                "position_id": "p1", "symbol": "SPY", "strategy": "put_credit_spread",
                "short_strike": 500, "long_strike": 495, "expiration": "2026-07-18",
                "quantity": 1, "current_value": -120.0, "unrealized_pnl": -45.0,
                "current_short_delta": -0.42, "rescue_state": "critical", "heat": 82.0,
                "underlying": 498.0,
            },
            {
                "position_id": "p2", "symbol": "QQQ", "strategy": "call_credit_spread",
                "short_strike": 400, "long_strike": 405, "expiration": "2026-07-25",
                "quantity": 2, "current_value": 30.0, "unrealized_pnl": 20.0,
                "current_short_delta": 0.18, "rescue_state": "ok", "heat": 5.0,
            },
            {
                "position_id": "p3", "symbol": "IWM", "strategy": "iron_condor",
                "short_strike": 200, "long_strike": 195, "expiration": "2026-07-18",
                "quantity": 1, "current_value": -10.0, "unrealized_pnl": -8.0,
                "current_short_delta": -0.30, "rescue_state": "tested", "heat": 55.0,
            },
        ]
    }


def test_at_risk_rows_filters_and_sorts():
    rows = rescue.at_risk_rows(_paper_view(), {"signals": [{"symbol": "AAPL"}]})
    # only critical + tested, not ok; sorted by heat desc
    assert [r["id"] for r in rows] == ["p1", "p3"]
    assert all(r["source"] == "paper" for r in rows)
    top = rows[0]
    assert top["symbol"] == "SPY"
    assert top["strategy"] == "put_credit_spread"
    assert top["strikes"] == "500.00/495.00"
    assert top["state"] == "critical"
    assert top["heat"] == 82.0
    assert top["short_delta"] == -0.42
    assert top["pnl"] == -45.0


def test_at_risk_rows_empty_and_none():
    assert rescue.at_risk_rows(None, None) == []
    assert rescue.at_risk_rows({}, {}) == []
    assert rescue.at_risk_rows({"positions": []}, {"signals": []}) == []


def test_at_risk_rows_captured_no_state_excluded():
    captured = {"signals": [{"symbol": "AAPL", "type": "put_credit_spread",
                             "short_strike": 150, "long_strike": 145}]}
    rows = rescue.at_risk_rows({"positions": []}, captured)
    assert rows == []


def test_at_risk_rows_captured_cut_included_keyed_by_signal_id():
    # A captured signal flagged at-risk (e.g. CUT escalated to tested) appears on
    # the board, sourced 'captured' and keyed by signal_id (not symbol).
    captured = {"signals": [{
        "signal_id": "AAPL_0_PCS_150", "symbol": "AAPL", "type": "PCS",
        "short_strike": 150, "long_strike": 145, "expiration": "2026-07-18",
        "current_short_delta": -0.35, "unrealized_pnl": -60.0,
        "rescue_state": "tested", "heat": 60.0,
    }]}
    rows = rescue.at_risk_rows({"positions": []}, captured)
    assert len(rows) == 1
    r = rows[0]
    assert r["id"] == "AAPL_0_PCS_150"   # signal_id, not the symbol
    assert r["source"] == "captured"
    assert r["strategy"] == "PCS"
    assert r["state"] == "tested"
    assert r["heat"] == 60.0


def test_at_risk_rows_pnl_rounded_to_2dp():
    captured = {"signals": [{
        "signal_id": "S1", "symbol": "MRVL", "type": "PCS",
        "short_strike": 285, "long_strike": 280, "expiration": "2026-07-18",
        "unrealized_pnl": -155.99999999999997, "current_short_delta": -0.3499999,
        "rescue_state": "critical", "heat": 60.0,
    }]}
    r = rescue.at_risk_rows({"positions": []}, captured)[0]
    assert r["pnl"] == -156.0
    assert r["short_delta"] == -0.35


def test_at_risk_columns_strike_date_no_underlying():
    fields = [c["field"] for c in rescue.at_risk_columns()]
    labels = [c["label"] for c in rescue.at_risk_columns()]
    assert "underlying_vs_short" not in fields   # nonsensical column removed
    # The expiry column reads the ``expiration`` field. Its LABEL is pinned by
    # ``test_the_expiry_column_is_not_called_a_strike_date`` below - it used to
    # say "Strike Date", which named a quantity a two-strike spread does not
    # have.
    assert "expiration" in fields
    assert "DTE" not in labels


def test_cash_text_credit_debit_zero():
    cr = rescue.cash_text(120.0)
    assert cr["text"] == "+$120.00"
    assert cr["color"] == rescue.CASH_GREEN

    db = rescue.cash_text(-45.0)
    assert db["text"] == "-$45.00"
    assert db["color"] == rescue.CASH_RED

    z = rescue.cash_text(0)
    assert z["text"] == "$0.00"
    assert z["color"] == rescue.CASH_NEUTRAL

    n = rescue.cash_text(None)
    assert n["text"] == "$0.00"
    assert n["color"] == rescue.CASH_NEUTRAL


def _advisory(candidates=None, error=None, apply_result=None):
    adv = {
        "position_id": "p1", "symbol": "SPY", "strategy": "PCS",
        "state": "tested", "heat": 72.0,
        "mark": {"underlying": 498.0, "current_value": -120.0,
                 "unrealized_pnl": -45.0, "short_delta": -0.42, "dte": 6},
        "context": ["short strike tested"],
        "candidates": candidates if candidates is not None else [],
    }
    if error is not None:
        adv["error"] = error
    if apply_result is not None:
        adv["apply_result"] = apply_result
    return adv


def _candidate(**over):
    base = {
        "action": "roll_out", "label": "Roll out 1 week", "apply_kind": "execute",
        "gross_cash": -50.0, "commission": 1.30, "net_cash": -51.30,
        "new_max_loss": -300.0, "new_breakeven": 497.0, "new_short_delta": -0.25,
        "new_width": 5.0, "new_expiry": "2026-07-25", "dte_after": 13,
        "est_fill_legs": [
            {"side": "SELL", "right": "PUT", "strike": 500, "expiry": "2026-07-25",
             "qty": 1, "price": 1.20},
            {"side": "BUY", "right": "PUT", "strike": 495, "expiry": "2026-07-25",
             "qty": 1, "price": 0.60},
        ],
        "rationale": ["reduces delta"], "context": ["debit roll"],
        "warnings": ["uses margin"], "score": 0.81,
    }
    base.update(over)
    return base


def test_candidate_card_rows_two_candidates():
    adv = _advisory(candidates=[_candidate(), _candidate(label="Convert to IC",
                                                         action="convert_ic")])
    rows = rescue.candidate_card_rows(adv)
    assert len(rows) == 2
    c0 = rows[0]
    assert c0["title"] == "Roll out 1 week"
    assert c0["apply_kind"] == "execute"
    assert c0["net_text"]["text"] == "-$51.30"  # cash_text formatting
    assert c0["score"] == 0.81
    # metrics include formatted entries; delta 2dp, cash $
    joined = " | ".join(c0["metrics"])
    assert "new_short_delta" in joined.lower() or "delta" in joined.lower()
    assert any("-0.25" in m for m in c0["metrics"])
    # legs formatted
    assert c0["legs"][0] == "SELL PUT 500.00 @1.20"
    assert c0["rationale"] == ["reduces delta"]
    assert c0["context"] == ["debit roll"]
    assert c0["warnings"] == ["uses margin"]


def test_candidate_card_rows_skips_none_metrics():
    adv = _advisory(candidates=[_candidate(new_breakeven=None, new_width=None)])
    rows = rescue.candidate_card_rows(adv)
    metrics = rows[0]["metrics"]
    assert not any("breakeven" in m.lower() for m in metrics)
    assert not any("width" in m.lower() for m in metrics)


def test_candidate_card_rows_error_and_empty():
    assert rescue.candidate_card_rows(_advisory(error="prices moved")) == []
    assert rescue.candidate_card_rows(_advisory(candidates=[])) == []
    assert rescue.candidate_card_rows(None) == []


def test_candidate_card_close_shows_realized_pnl_not_max_loss():
    # A full close: show the P/L LOCKED IN, suppress the trivial "Max loss after: $0".
    close = _candidate(action="close", label="Sell to close", gross_cash=2150.0,
                       commission=13.0, net_cash=2137.0, realized_pnl=-850.0,
                       new_max_loss=0.0, new_breakeven=None, new_short_delta=None,
                       new_width=None, new_expiry=None)
    row = rescue.candidate_card_rows(_advisory(candidates=[close]))[0]
    assert row["realized_text"]["text"] == "-$850.00"     # colored, the actual loss
    assert not any("max loss" in m.lower() for m in row["metrics"])  # $0 suppressed


def test_candidate_card_partial_close_keeps_max_loss_and_shows_realized():
    # A partial close keeps a residual position → "Max loss after" IS meaningful.
    partial = _candidate(action="partial_close", label="Close 5 of 10",
                         realized_pnl=-425.0, new_max_loss=735.0,
                         new_breakeven=None, new_short_delta=None, new_width=None,
                         new_expiry=None)
    row = rescue.candidate_card_rows(_advisory(candidates=[partial]))[0]
    assert row["realized_text"]["text"] == "-$425.00"
    assert any("max loss after" in m.lower() for m in row["metrics"])


def test_candidate_card_non_close_has_no_realized_text():
    row = rescue.candidate_card_rows(_advisory(candidates=[_candidate()]))[0]
    assert row["realized_text"] is None


def test_summary_line_normal():
    adv = _advisory(candidates=[_candidate(), _candidate()])
    line = rescue.summary_line(adv)
    assert "SPY" in line
    assert "PCS" in line
    assert "TESTED" in line
    assert "72" in line
    assert "2" in line  # 2 rescue options


def test_summary_line_error():
    adv = _advisory(error="no chain data")
    assert rescue.summary_line(adv) == "no chain data"


def test_summary_line_with_apply_result_ok():
    adv = _advisory(candidates=[_candidate()],
                    apply_result={"ok": True, "action": "convert_ic"})
    line = rescue.summary_line(adv)
    assert "Applied convert_ic" in line


def test_summary_line_with_apply_result_stale():
    adv = _advisory(candidates=[_candidate()],
                    apply_result={"ok": False, "stale": True, "action": "roll_out"})
    line = rescue.summary_line(adv)
    # The stale branch must report that NOTHING HAPPENED, not merely that
    # prices moved - the engine aborts without mutating. See
    # ``test_a_stale_apply_says_nothing_was_applied``.
    assert "nothing applied" in line.lower()
    assert "prices moved" in line.lower()


# ── ad-hoc trade rescue (pure spec mapping from leg-editor legs) ──────────────
def _leg(option_type, side, strike, *, premium=1.0, expiry="2026-07-18", qty=1):
    """A leg-editor leg dict (option_type "call"/"put", side "long"/"short")."""
    return {"option_type": option_type, "side": side, "strike": strike,
            "premium": premium, "expiry": expiry, "qty": qty}


def test_adhoc_spec_from_legs_pcs():
    legs = [_leg("put", "short", 500, premium=1.20),
            _leg("put", "long", 495, premium=0.60)]
    spec = rescue.adhoc_spec_from_legs("spy", legs)
    assert "error" not in spec
    assert spec["symbol"] == "SPY"           # upper-cased
    assert spec["strategy"] == "PCS"
    assert spec["short_strike"] == 500
    assert spec["long_strike"] == 495
    assert spec["expiration"] == "2026-07-18"
    assert spec["quantity"] == 1
    assert round(spec["entry_credit"], 2) == 0.60   # 1.20 short − 0.60 long
    # No call fields for a PCS.
    assert "call_short" not in spec and "call_long" not in spec


def test_adhoc_spec_from_legs_ccs():
    legs = [_leg("call", "short", 400, premium=1.50),
            _leg("call", "long", 405, premium=0.70)]
    spec = rescue.adhoc_spec_from_legs("QQQ", legs)
    assert "error" not in spec
    assert spec["strategy"] == "CCS"
    assert spec["short_strike"] == 400 and spec["long_strike"] == 405
    assert round(spec["entry_credit"], 2) == 0.80
    assert "call_short" not in spec


def test_adhoc_spec_from_legs_ic():
    legs = [_leg("put", "short", 195, premium=1.00),
            _leg("put", "long", 190, premium=0.50),
            _leg("call", "short", 210, premium=1.20),
            _leg("call", "long", 215, premium=0.60)]
    spec = rescue.adhoc_spec_from_legs("IWM", legs)
    assert "error" not in spec
    assert spec["strategy"] == "IC"
    assert spec["short_strike"] == 195 and spec["long_strike"] == 190
    assert spec["call_short"] == 210 and spec["call_long"] == 215
    assert round(spec["entry_credit"], 2) == 1.10   # (1.00+1.20) − (0.50+0.60)


def test_adhoc_spec_from_legs_iron_fly():
    # NBIS-style iron fly: put + call shorts share the 175 strike (allowed).
    legs = [_leg("put", "short", 175, premium=15.70),
            _leg("put", "long", 150, premium=9.05),
            _leg("call", "short", 175, premium=56.97),
            _leg("call", "long", 200, premium=43.15)]
    spec = rescue.adhoc_spec_from_legs("NBIS", legs)
    assert "error" not in spec
    assert spec["strategy"] == "IC"
    assert spec["short_strike"] == 175 and spec["long_strike"] == 150
    assert spec["call_short"] == 175 and spec["call_long"] == 200
    # (15.70+56.97) − (9.05+43.15) = 20.47
    assert round(spec["entry_credit"], 2) == 20.47


def test_adhoc_spec_from_legs_quantity_from_short_leg():
    legs = [_leg("put", "short", 500, premium=1.20, qty=3),
            _leg("put", "long", 495, premium=0.60, qty=3)]
    spec = rescue.adhoc_spec_from_legs("SPY", legs)
    assert spec["quantity"] == 3


def test_adhoc_spec_from_legs_single_long_call():
    spec = rescue.adhoc_spec_from_legs("SPY", [_leg("call", "long", 500, premium=3.20, qty=2)])
    assert spec["strategy"] == "LONG_CALL"
    assert spec["short_strike"] == 500
    assert spec["quantity"] == 2
    assert spec["entry_credit"] == -3.20   # long pays a debit → negative


def test_adhoc_spec_from_legs_single_naked_put():
    spec = rescue.adhoc_spec_from_legs("SPY", [_leg("put", "short", 490, premium=1.80)])
    assert spec["strategy"] == "NAKED_PUT"
    assert spec["short_strike"] == 490
    assert spec["entry_credit"] == 1.80    # naked receives a credit → positive


def test_adhoc_spec_from_legs_single_long_put_and_naked_call():
    assert rescue.adhoc_spec_from_legs(
        "SPY", [_leg("put", "long", 480, premium=2.0)])["strategy"] == "LONG_PUT"
    assert rescue.adhoc_spec_from_legs(
        "SPY", [_leg("call", "short", 520, premium=2.5)])["strategy"] == "NAKED_CALL"


def test_adhoc_spec_from_legs_only_shorts_errors():
    legs = [_leg("put", "short", 500), _leg("put", "short", 495)]
    spec = rescue.adhoc_spec_from_legs("SPY", legs)
    assert "error" in spec


def test_adhoc_spec_from_legs_bear_put_debit():
    # long higher put + short lower put = put debit spread.
    legs = [_leg("put", "long", 500, premium=1.20),
            _leg("put", "short", 495, premium=0.60)]
    spec = rescue.adhoc_spec_from_legs("SPY", legs)
    assert spec["strategy"] == "VERT_PUT_DEBIT"
    assert spec["long_strike"] == 500
    assert spec["short_strike"] == 495
    assert spec["entry_credit"] == -0.60   # net debit (0.60 − 1.20) → negative, allowed


def test_adhoc_spec_from_legs_bull_call_debit():
    # long lower call + short higher call = call debit spread.
    legs = [_leg("call", "long", 500, premium=3.00),
            _leg("call", "short", 505, premium=1.50)]
    spec = rescue.adhoc_spec_from_legs("SPY", legs)
    assert spec["strategy"] == "VERT_CALL_DEBIT"
    assert spec["long_strike"] == 500
    assert spec["short_strike"] == 505
    assert spec["entry_credit"] == -1.50


def test_adhoc_spec_from_legs_credit_spreads_still_map():
    # regression: a genuine PCS still maps to PCS (not confused with a debit).
    pcs = rescue.adhoc_spec_from_legs("SPY", [_leg("put", "short", 500, premium=1.20),
                                              _leg("put", "long", 495, premium=0.60)])
    assert pcs["strategy"] == "PCS" and pcs["entry_credit"] == 0.60


def test_adhoc_spec_from_legs_call_condor():
    # long 95, short 100, short 105, long 110 = long call condor (debit).
    legs = [_leg("call", "long", 95, premium=8.0),
            _leg("call", "short", 100, premium=5.0),
            _leg("call", "short", 105, premium=3.0),
            _leg("call", "long", 110, premium=1.5)]
    spec = rescue.adhoc_spec_from_legs("SPY", legs)
    assert spec["strategy"] == "CONDOR_CALL"
    assert spec["quantity"] == 1
    assert [l["strike"] for l in spec["legs"]] == [95, 100, 105, 110]
    assert [l["side"] for l in spec["legs"]] == ["long", "short", "short", "long"]
    # entry_credit = (5+3) - (8+1.5) = -1.5 (a debit)
    assert spec["entry_credit"] == -1.5


def test_adhoc_spec_from_legs_put_butterfly_1_2_1():
    # long 90, short 2x 100, long 110 = long put butterfly (debit).
    legs = [_leg("put", "long", 90, premium=1.0),
            _leg("put", "short", 100, premium=4.0, qty=2),
            _leg("put", "long", 110, premium=9.0)]
    spec = rescue.adhoc_spec_from_legs("SPY", legs)
    assert spec["strategy"] == "BUTTERFLY_PUT"
    assert spec["quantity"] == 1
    body = next(l for l in spec["legs"] if l["strike"] == 100)
    assert body["side"] == "short" and body["qty"] == 2
    # entry_credit = (4*2) - (1 + 9) = -2.0 (a debit)
    assert spec["entry_credit"] == -2.0


def test_adhoc_spec_from_legs_butterfly_split_body_legs():
    # body entered as two qty-1 short legs at the same strike → still a butterfly.
    legs = [_leg("call", "long", 95, premium=8.0),
            _leg("call", "short", 100, premium=5.0),
            _leg("call", "short", 100, premium=5.0),
            _leg("call", "long", 105, premium=3.0)]
    spec = rescue.adhoc_spec_from_legs("SPY", legs)
    assert spec["strategy"] == "BUTTERFLY_CALL"
    assert spec["quantity"] == 1
    body = next(l for l in spec["legs"] if l["strike"] == 100)
    assert body["qty"] == 2


def test_adhoc_spec_from_legs_multi_lot_condor():
    # a 2-lot call condor → quantity 2, per-unit legs.
    legs = [_leg("call", "long", 95, premium=8.0, qty=2),
            _leg("call", "short", 100, premium=5.0, qty=2),
            _leg("call", "short", 105, premium=3.0, qty=2),
            _leg("call", "long", 110, premium=1.5, qty=2)]
    spec = rescue.adhoc_spec_from_legs("SPY", legs)
    assert spec["strategy"] == "CONDOR_CALL"
    assert spec["quantity"] == 2
    assert all(l["qty"] == 1 for l in spec["legs"])   # per-unit
    assert spec["entry_credit"] == -1.5               # still per-unit per-share


def test_adhoc_spec_from_legs_short_condor_falls_through_to_error():
    # inverted (short) condor = a credit; nets don't match [+,-,-,+] → not supported.
    legs = [_leg("call", "short", 95, premium=8.0),
            _leg("call", "long", 100, premium=5.0),
            _leg("call", "long", 105, premium=3.0),
            _leg("call", "short", 110, premium=1.5)]
    spec = rescue.adhoc_spec_from_legs("SPY", legs)
    assert "error" in spec


def test_adhoc_spec_from_legs_multi_expiry_errors():
    legs = [_leg("put", "short", 500, expiry="2026-07-18"),
            _leg("put", "long", 495, expiry="2026-08-15")]
    spec = rescue.adhoc_spec_from_legs("SPY", legs)
    assert "error" in spec
    assert "single expiration" in spec["error"].lower()


def test_adhoc_spec_from_legs_net_debit_errors():
    # A valid PCS structure, but the short premium is below the long → net debit.
    legs = [_leg("put", "short", 500, premium=0.40),
            _leg("put", "long", 495, premium=0.90)]
    spec = rescue.adhoc_spec_from_legs("SPY", legs)
    assert "error" in spec
    assert "credit" in spec["error"].lower()


def test_adhoc_spec_from_legs_missing_strike_errors():
    legs = [_leg("put", "short", None, premium=1.20),
            _leg("put", "long", 495, premium=0.60)]
    spec = rescue.adhoc_spec_from_legs("SPY", legs)
    assert "error" in spec


def test_adhoc_spec_from_legs_empty_errors():
    assert "error" in rescue.adhoc_spec_from_legs("SPY", [])
    assert "error" in rescue.adhoc_spec_from_legs("SPY", None)


def test_render_graceful_empty_cache():
    """render() paints the two-tab page (At-Risk Board + the Calculator-style
    Ad-hoc Trade leg editor) without crashing on a cold/empty cache — the Tier-3
    graceful-empty path. Rendering inside a slot context exercises the widget
    wiring + initial paint (the webgui suite has no NiceGUI User fixture)."""
    import bus_client
    from nicegui import ui

    bus_client.reset()  # fresh empty fakeredis cache (no service writes)
    with ui.card():
        rescue.render()  # must not raise (builds tabs, board + ad-hoc leg editor)


# ── rescue_highlight lives beside heat_border_class, once (2026-08-20) ─────

def test_rescue_highlight_tints_only_at_risk_rows():
    from pages.options.rescue import AT_RISK_STATES, heat_border_class, rescue_highlight
    for state in AT_RISK_STATES:
        assert rescue_highlight(state, 60) == heat_border_class(60)
    for state in (None, "", "ok", "healthy", "closed"):
        assert rescue_highlight(state, 60) == ""


def test_the_three_tables_share_one_rescue_highlight():
    """captured / paper / portfolio each carried a byte-identical wrapper and its
    own _AT_RISK_STATES tuple, all delegating to the same heat_border_class."""
    from pages.options import captured, paper, portfolio
    from pages.options.rescue import rescue_highlight
    for mod in (captured, paper, portfolio):
        assert mod.rescue_highlight is rescue_highlight, mod.__name__


# ── the stale-price guard must say that nothing happened ─────────────────────
def test_a_stale_apply_says_nothing_was_applied():
    """The page's most consequential sentence, and it was missing a fact.

    The guard ABORTS WITHOUT MUTATING — ``paper_adjust`` says "stale
    (re-review) and nothing is mutated", ``handlers`` says it "aborts (stale)
    without mutating when prices have drifted". The reader was told only that
    prices moved, which on a page whose Apply button was just pressed reads as
    easily as "it went through" as "nothing happened"."""
    line = rescue.summary_line({
        "symbol": "SPY", "strategy": "PCS", "state": "tested", "heat": 72,
        "candidates": [],
        "apply_result": {"ok": False, "stale": True, "action": "roll"}})
    assert line.lower().startswith("nothing applied")
    assert "re-review" not in line.lower()


def test_an_applied_rescue_still_reads_as_done():
    line = rescue.summary_line({
        "symbol": "SPY", "strategy": "PCS", "state": "tested", "heat": 72,
        "candidates": [], "apply_result": {"ok": True, "action": "roll"}})
    assert line.startswith("Applied roll")


# ── column labels name the reading ───────────────────────────────────────────
def test_at_risk_column_labels_say_what_the_cell_holds():
    labels = [c["label"] for c in rescue.at_risk_columns()]
    assert labels == ["Symbol", "Strategy", "Strikes", "Expiry", "Short delta",
                      "Open P/L", "Heat", "Risk state"]


def test_the_expiry_column_is_not_called_a_strike_date():
    """It holds ``expiration``. There is no such thing as a strike DATE on a
    spread carrying two strikes."""
    labels = {c["name"]: c["label"] for c in rescue.at_risk_columns()}
    assert labels["strike_date"] == "Expiry"


def test_the_table_and_the_cards_name_the_short_delta_the_same_way():
    """One number, one screen, two names: the table said "delta short" while the
    candidate cards' own metric list said "Short delta"."""
    labels = {c["label"] for c in rescue.at_risk_columns()}
    card_metric_labels = {label for _key, label, _fmt in rescue._CANDIDATE_METRICS}
    assert "Short delta" in labels
    assert "Short delta" in card_metric_labels


def test_risk_state_does_not_reuse_the_paper_ledgers_Status():
    """The Paper Ledger's Status column means OPEN/CLOSED. This one means
    TESTED/CRITICAL. One word on two different things is the drift these passes
    exist to close."""
    from pages.options import paper
    labels = {c["label"] for c in rescue.at_risk_columns()}
    assert "Risk state" in labels and "Status" not in labels
    assert "Status" in {c["label"] for c in paper.paper_columns()}


def test_the_rescue_help_explains_the_stale_price_guard():
    """The guard is the page's main safety property and the help never
    mentioned it — a reader who saw "Prices moved" had nothing to check it
    against."""
    import page_help
    text = page_help.HELP_MD["/options/rescue"]
    low = text.lower()
    assert "prices moved" in low or "moved" in low
    assert "nothing" in low
    assert "manual" in low          # not every option is one the app can place


def test_the_rescue_help_calls_the_columns_what_the_screen_calls_them():
    import page_help
    text = page_help.HELP_MD["/options/rescue"]
    for gone in ("dispatches a (simulated) paper adjustment",):
        assert gone not in text, gone


# ── the page kit (2026-09-19 consistency standard) ──────────────────────────
def test_the_rescue_menu_spinner_is_not_inside_what_the_repaint_clears():
    """board_busy was built INSIDE cards_col, and every row click cleared
    cards_col before showing it - so the spinner was deleted on first use."""
    import inspect

    src = inspect.getsource(rescue.render)
    assert "build_busy(cards_col" not in src
    assert "build_busy(adhoc_cards_col" not in src
    assert "advisory.busy" in src and "adhoc_advice.busy" in src


def test_one_loading_indicator_not_two():
    import inspect

    src = inspect.getsource(rescue.render)
    assert "ui.spinner(" not in src


def test_apply_asks_with_cancel_first_via_the_kit():
    import inspect

    src = inspect.getsource(rescue.render)
    assert "apply_dlg = kit.confirm(" in src


def test_the_adhoc_symbol_uses_the_one_symbol_field():
    import inspect

    assert "kit.symbol_field(" in inspect.getsource(rescue.render)
def _render_nested_source(name):
    """The source of ONE nested function inside ``rescue.render``.

    They are closures over the page's widgets, so ``inspect.getsource`` cannot
    reach them from outside - the render source is parsed and the named
    ``FunctionDef`` handed back, which keeps these assertions scoped to the
    function that must carry the behaviour rather than to the whole page."""
    import ast
    import inspect
    import textwrap

    src = textwrap.dedent(inspect.getsource(rescue.render))
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return ast.get_source_segment(src, node)
    raise AssertionError(f"rescue.render has no nested {name}()")


def test_the_adhoc_load_button_spins_until_the_chain_lands():
    """The standard: a button that starts work shows its own spinner and stays
    disabled until the result lands. The release is in ``_adhoc_apply_chain``
    because that runs for an EMPTY or failed chain too - a release on the happy
    path alone would leave the button spinning on exactly the fetch that went
    wrong."""
    load = _render_nested_source("_adhoc_load")
    apply_chain = _render_nested_source("_adhoc_apply_chain")
    assert "kit.set_busy(adhoc_load_btn)" in load
    assert "kit.set_busy(adhoc_load_btn, False)" in apply_chain


def test_an_empty_symbol_never_leaves_the_load_button_spinning():
    """The empty-symbol early return comes BEFORE the busy: nothing is enqueued,
    so nothing would ever arrive to release it."""
    load = _render_nested_source("_adhoc_load")
    lines = load.splitlines()
    assert any("kit.set_busy(adhoc_load_btn)" in ln for ln in lines)
    ret = next(i for i, ln in enumerate(lines) if ln.strip() == "return")
    busy = next(i for i, ln in enumerate(lines)
                if "kit.set_busy(adhoc_load_btn)" in ln)
    assert ret < busy, "the empty-symbol return must precede the busy"


# ── a ratio is not a spread (2026-10-07) ────────────────────────────────────

def _adhoc_leg(option_type, side, strike, qty=1, premium=1.0):
    return {"option_type": option_type, "side": side, "strike": strike,
            "expiry": "2026-11-06", "qty": qty, "premium": premium}


def test_a_one_by_two_is_refused_not_read_as_a_credit_spread():
    """The docstring has always said a ratio is an error. The code classified
    by leg SHAPE alone, so a call backspread - short 1, long 2 further out -
    was read as a call credit spread of one contract, its second long ignored."""
    legs = [_adhoc_leg("call", "short", 100, qty=1, premium=2.1),
            _adhoc_leg("call", "long", 103, qty=2, premium=0.85)]
    spec = rescue.adhoc_spec_from_legs("SPY", legs)
    assert "error" in spec and "strategy" not in spec
    assert "quantity" in spec["error"]


def test_unequal_quantities_are_refused_for_every_two_leg_and_condor_shape():
    shapes = [
        [_adhoc_leg("put", "short", 100, 1, 2.0), _adhoc_leg("put", "long", 95, 2, 0.5)],
        [_adhoc_leg("call", "long", 100, 1, 2.0), _adhoc_leg("call", "short", 105, 3, 0.5)],
        [_adhoc_leg("put", "short", 95, 1, 1.0), _adhoc_leg("put", "long", 90, 1, 0.4),
         _adhoc_leg("call", "short", 105, 2, 1.0), _adhoc_leg("call", "long", 110, 2, 0.4)],
    ]
    for legs in shapes:
        spec = rescue.adhoc_spec_from_legs("SPY", legs)
        assert "error" in spec, legs


def test_equal_quantities_still_map_and_carry_the_quantity():
    legs = [_adhoc_leg("call", "short", 100, qty=3, premium=2.1),
            _adhoc_leg("call", "long", 103, qty=3, premium=0.85)]
    spec = rescue.adhoc_spec_from_legs("SPY", legs)
    assert spec["strategy"] == "CCS" and spec["quantity"] == 3


def test_a_butterflys_one_two_one_is_still_recognised():
    """The range structures carry their own ratio and are read before the check."""
    legs = [_adhoc_leg("call", "long", 95, 1, 6.0), _adhoc_leg("call", "short", 100, 2, 3.0),
            _adhoc_leg("call", "long", 105, 1, 1.0)]
    assert rescue.adhoc_spec_from_legs("SPY", legs)["strategy"] == "BUTTERFLY_CALL"


def test_the_backspread_templates_are_not_rescue_structures():
    assert "CALL_BACKSPREAD" not in rescue.RESCUE_ADHOC_SUPPORTED
    assert "PUT_BACKSPREAD" not in rescue.RESCUE_ADHOC_SUPPORTED


# ── the whole trade after a choice: worst case, best case, the chances ───────

_OUTCOME = {"expiry": "2026-12-24", "locked": None, "worst": -1055.2, "best": -55.2,
            "loss_unlimited": False, "gain_unlimited": False,
            "chance_profit": 0.0, "chance_beats_close": 0.4126}


def test_an_outcome_reads_as_worst_case_best_case_and_the_chances():
    from pages.options import rescue
    cells = rescue.outcome_cells(_OUTCOME)
    assert [(label, cell["text"]) for label, cell in cells] == [
        ("Worst case", "-$1,055.20"), ("Best case", "-$55.20"),
        ("Chance of profit", "0.00%"), ("Chance it beats closing now", "41.26%")]
    assert cells[0][1]["class"] == rescue.cash_class(-1)
    assert rescue.outcome_note(_OUTCOME) == rescue.OUTCOME_NOTE.format(expiry="2026-12-24")


def test_an_unlimited_side_is_a_word_and_a_locked_result_is_one_figure():
    from pages.options import rescue
    long_call = dict(_OUTCOME, worst=-750.0, best=None, gain_unlimited=True,
                     chance_profit=None, chance_beats_close=None)
    assert [(label, cell["text"]) for label, cell in rescue.outcome_cells(long_call)] == [
        ("Worst case", "-$750.00"), ("Best case", "Unlimited")]
    naked = dict(long_call, worst=None, best=750.0, gain_unlimited=False,
                 loss_unlimited=True)
    assert rescue.outcome_cells(naked)[0] == (
        "Worst case", {"text": "Unlimited loss", "class": rescue.cash_class(-1)})
    locked = {"locked": -272.6, "worst": -272.6, "best": -272.6, "expiry": None}
    assert [(label, cell["text"]) for label, cell in rescue.outcome_cells(locked)] == [
        ("Locks in", "-$272.60")]
    assert rescue.outcome_note(locked) == ""


def test_an_outcome_not_worked_out_shows_nothing_never_a_zero():
    from pages.options import rescue
    assert rescue.outcome_cells(None) == [] and rescue.outcome_cells({}) == []
    assert rescue.outcome_note(None) == ""
    assert rescue.hold_cells({}) == [] and rescue.hold_cells(None) == []


def test_a_card_with_an_outcome_carries_one_risk_number():
    """The engine's "Max loss after" is the remaining position's alone; the
    worst case is the whole trade's. A card shows the second and not both."""
    from pages.options import rescue
    cand = {"action": "roll_down_out", "label": "Roll", "new_max_loss": 780.0,
            "new_short_delta": 0.24}
    (plain,) = rescue.candidate_card_rows({"candidates": [cand]})
    assert "Max loss after: $780.00" in plain["metrics"] and plain["outcome"] == []
    (card,) = rescue.candidate_card_rows({"candidates": [dict(cand, outcome=_OUTCOME)]})
    assert not [m for m in card["metrics"] if m.startswith("Max loss after")]
    assert "Short delta: 0.24" in card["metrics"]
    assert card["outcome"][0][0] == "Worst case" and card["outcome_note"]


# ── condor or butterfly ──────────────────────────────────────────────────────

def test_the_verdict_is_its_headline_and_its_reasons():
    from pages.options import rescue as page
    adv = {"verdict": {"headline": "The condor fits better.", "reasons": ["A.", "B."]}}
    assert page.verdict_lines(adv) == ("The condor fits better.", ["A.", "B."])
    for none in (None, {}, {"verdict": None}, {"verdict": {}}, dict(adv, error="x")):
        assert page.verdict_lines(none) is None


def test_the_expected_result_is_a_card_figure_and_absent_when_unknown():
    from pages.options import rescue as page
    out = {"worst": -800.0, "best": 200.0, "expected": -41.0, "expiry": "2026-12-18"}
    cells = {label: cell["text"] for label, cell in page.outcome_cells(out)}
    assert cells["Expected result"] == "-$41.00"
    assert "Expected result" not in dict(page.outcome_cells(dict(out, expected=None)))


# --- "Raises the worst case" (2026-12-01) -----------------------------------
def test_a_choice_that_can_lose_more_than_holding_is_flagged():
    hold = {"worst": -1400.0, "loss_unlimited": False}
    assert rescue.raises_risk({"worst": -2147.0, "loss_unlimited": False}, hold) is True
    assert rescue.raises_risk({"worst": -881.0, "loss_unlimited": False}, hold) is False
    assert rescue.raises_risk({"worst": -1400.2, "loss_unlimited": False}, hold) is False


def test_an_unlimited_loss_is_flagged_unless_holding_is_unlimited_too():
    capped = {"worst": -1400.0, "loss_unlimited": False}
    naked = {"worst": None, "loss_unlimited": True}
    assert rescue.raises_risk(naked, capped) is True
    assert rescue.raises_risk(naked, naked) is False


def test_no_flag_without_both_outcomes():
    assert rescue.raises_risk(None, {"worst": -1.0}) is None
    assert rescue.raises_risk({"worst": -1.0}, None) is None


def test_the_card_carries_the_flag():
    adv = {"hold": {"worst": -1400.0, "loss_unlimited": False},
           "candidates": [{"action": "broken_wing", "label": "BW",
                           "outcome": {"worst": -2147.0, "loss_unlimited": False}},
                          {"action": "convert_ic", "label": "IC",
                           "outcome": {"worst": -881.0, "loss_unlimited": False}}]}
    assert [c["raises_risk"] for c in rescue.candidate_card_rows(adv)] == [True, False]
