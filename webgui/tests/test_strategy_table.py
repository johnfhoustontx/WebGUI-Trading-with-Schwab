"""Unit tests for the multi-strategy swing-scan display builders.

Pure functions in ``pages/options/strategy_table.py`` — no ``ui.`` calls. The
new normalized signal shape (LONG_CALL/LONG_PUT/.../IRON_CONDOR with a ``legs``
list, ``family``, ``bias``, ``net_debit``/``net_credit``, ``breakevens``, …) is
exercised across each type: a long call (unbounded max profit), a debit vertical,
an adapted PCS, and an iron condor.
"""
from pages.options import strategy_table as st
from pages.options.theme import TXT_POS, TXT_NEG, TXT_NEUTRAL, TXT_WARN


# --- sample normalized signals --------------------------------------------

def _long_call():
    return {
        "id": "lc1", "symbol": "AAPL", "type": "LONG_CALL", "family": "DIRECTIONAL",
        "strategy_label": "Long Call", "bias": "bullish",
        "legs": [{"kind": "call", "side": "long", "strike": 450,
                  "expiration": "2026-08-21", "qty": 1, "mark": 2.50}],
        "expiration": "2026-08-21", "dte": 30,
        "net_debit": 2.50, "net_credit": None, "max_profit": None,  # unbounded
        "max_loss": 250, "capital": 250, "breakevens": [452.5], "pop_pct": 41.0,
        "rr": None, "composite_score": 72.0, "grade": "B",
        "underlying_price": 449.0, "unbounded": True,
    }


def _bull_call_debit():
    return {
        "id": "bc1", "symbol": "MSFT", "type": "BULL_CALL", "family": "VERTICAL",
        "strategy_label": "Call Debit Spread", "bias": "bullish",
        "legs": [{"kind": "call", "side": "long", "strike": 450,
                  "expiration": "2026-08-21", "qty": 1, "mark": 5.00},
                 {"kind": "call", "side": "short", "strike": 455,
                  "expiration": "2026-08-21", "qty": 1, "mark": 2.50}],
        "expiration": "2026-08-21", "dte": 25,
        "net_debit": 2.50, "net_credit": None, "max_profit": 250.0,
        "max_loss": 250.0, "capital": 250.0, "breakevens": [452.5], "pop_pct": 50.0,
        "rr": 1.0, "composite_score": 60.0, "grade": "B",
        "underlying_price": 451.0, "unbounded": False,
    }


def _pcs():
    return {
        "id": "p1", "symbol": "SPY", "type": "PCS", "family": "VERTICAL",
        "strategy_label": "Put Credit Spread", "bias": "bullish",
        "legs": [{"kind": "put", "side": "short", "strike": 440,
                  "expiration": "2026-08-21", "qty": 1, "mark": 1.70},
                 {"kind": "put", "side": "long", "strike": 435,
                  "expiration": "2026-08-21", "qty": 1, "mark": 0.50}],
        "expiration": "2026-08-21", "dte": 20,
        # net_credit is per-CONTRACT, like max_profit/max_loss/capital beside it
        # (payoff_metrics multiplies by 100). It read 1.70 — per-SHARE — which
        # made the whole fixture self-inconsistent and masked the credit unit bug.
        "net_debit": None, "net_credit": 170.0, "max_profit": 170.0,
        "max_loss": 330.0, "capital": 330.0, "breakevens": [438.30], "pop_pct": 68.0,
        "rr": 0.515, "composite_score": 88.0, "grade": "A",
        "underlying_price": 445.0, "unbounded": False,
    }


def _iron_condor():
    return {
        "id": "ic1", "symbol": "QQQ", "type": "IRON_CONDOR", "family": "NEUTRAL",
        "strategy_label": "Iron Condor", "bias": "neutral",
        "legs": [{"kind": "put", "side": "short", "strike": 380,
                  "expiration": "2026-08-21", "qty": 1, "mark": 1.20},
                 {"kind": "put", "side": "long", "strike": 375,
                  "expiration": "2026-08-21", "qty": 1, "mark": 0.60},
                 {"kind": "call", "side": "short", "strike": 420,
                  "expiration": "2026-08-21", "qty": 1, "mark": 1.10},
                 {"kind": "call", "side": "long", "strike": 425,
                  "expiration": "2026-08-21", "qty": 1, "mark": 0.50}],
        "expiration": "2026-08-21", "dte": 28,
        "net_debit": None, "net_credit": 1.20, "max_profit": 120.0,
        "max_loss": 380.0, "capital": 380.0, "breakevens": [378.80, 421.20],
        "pop_pct": 62.0, "rr": 0.315, "composite_score": 55.0, "grade": "C",
        "underlying_price": 400.0, "unbounded": False,
    }


# --- legs_summary ----------------------------------------------------------

def test_legs_summary_two_call_legs():
    assert st.legs_summary(_bull_call_debit()["legs"]) == "L 450.00C / S 455.00C"


def test_legs_summary_single_leg():
    assert st.legs_summary(_long_call()["legs"]) == "L 450.00C"


def test_legs_summary_pcs_puts():
    assert st.legs_summary(_pcs()["legs"]) == "S 440.00P / L 435.00P"


def test_legs_summary_iron_condor_four_legs():
    assert st.legs_summary(_iron_condor()["legs"]) == "S 380.00P / L 375.00P / S 420.00C / L 425.00C"


def test_legs_summary_empty_none():
    assert st.legs_summary([]) == "—"
    assert st.legs_summary(None) == "—"


def test_legs_summary_prints_a_whole_strike_to_two_places():
    legs = [{"kind": "call", "side": "long", "strike": 450.0}]
    assert st.legs_summary(legs) == "L 450.00C"


def test_legs_summary_prints_a_fractional_strike_to_two_places():
    legs = [{"kind": "put", "side": "short", "strike": 437.5}]
    assert st.legs_summary(legs) == "S 437.50P"


# --- debit_credit_text -----------------------------------------------------

def test_debit_credit_text_debit():
    assert st.debit_credit_text(_long_call()) == "-2.50 debit"


def test_debit_credit_text_credit():
    assert st.debit_credit_text(_pcs()) == "+170.00 credit"


def test_debit_credit_text_neither():
    assert st.debit_credit_text({"net_debit": None, "net_credit": None}) == "—"
    assert st.debit_credit_text({}) == "—"


# --- breakeven_text --------------------------------------------------------

def test_breakeven_text_single():
    assert st.breakeven_text(_pcs()) == "438.30"


def test_breakeven_text_two():
    assert st.breakeven_text(_iron_condor()) == "378.80 / 421.20"


def test_breakeven_text_empty():
    assert st.breakeven_text({"breakevens": []}) == "—"
    assert st.breakeven_text({}) == "—"


# --- strategy_columns ------------------------------------------------------

def test_strategy_columns_shape():
    cols = st.strategy_columns()
    assert isinstance(cols, list)
    # every column has the scanner's exact key shape
    for c in cols:
        assert set(c.keys()) >= {"name", "label", "field", "align"}
    names = [c["name"] for c in cols]
    for expected in ["strategy_label", "bias", "legs", "debit_credit",
                     "max_profit", "max_loss", "rr", "pop_pct", "breakevens",
                     "composite_score", "grade", "actions"]:
        assert expected in names


def test_strategy_columns_include_iv_rank():
    """The multi-strategy table (Strategy Finder + the Scanner's Directional tab)
    carries a Vol Rank column, sortable like the other data columns."""
    cols = {c["field"]: c for c in st.strategy_columns()}
    assert cols["iv_rank"]["label"] == "Vol Rank"
    assert cols["iv_rank"]["sortable"] is True


def test_strategy_rows_carry_iv_rank_rounded():
    """IV Rank from the signal shows as a whole number; absent → blank (None)."""
    sig = _long_call()
    sig["iv_rank"] = 63.2
    assert st.strategy_rows([sig])[0]["iv_rank"] == 63
    assert st.strategy_rows([_pcs()])[0]["iv_rank"] is None   # fixture has no iv_rank


def test_strategy_columns_actions_centered_and_not_sortable():
    cols = st.strategy_columns()
    actions = next(c for c in cols if c["name"] == "actions")
    assert actions["align"] == "center"
    assert not actions.get("sortable", False)


def test_strategy_columns_data_columns_sortable():
    cols = st.strategy_columns()
    score = next(c for c in cols if c["name"] == "composite_score")
    assert score["sortable"] is True


# --- strategy_rows ---------------------------------------------------------

def test_strategy_rows_sorted_by_score_desc():
    rows = st.strategy_rows([_bull_call_debit(), _pcs(), _long_call(), _iron_condor()])
    scores = [r["composite_score"] for r in rows]
    assert scores == [88.0, 72.0, 60.0, 55.0]


def test_strategy_rows_long_call_unbounded_max_profit():
    row = st.strategy_rows([_long_call()])[0]
    assert row["max_profit"] == "∞"
    assert row["rr"] == "—"
    assert row["debit_credit"] == "-2.50 debit"
    assert row["legs"] == "L 450.00C"
    # long options are now paper-tradeable (defined-risk debit = the premium paid)
    assert row["_allow_paper"] is True


def test_strategy_rows_debit_spread():
    row = st.strategy_rows([_bull_call_debit()])[0]
    assert row["debit_credit"] == "-2.50 debit"
    assert row["max_profit"] == "250.00"
    assert row["rr"] == "1.00"
    assert row["_allow_paper"] is True          # debit vertical → paper-tradeable


def _naked_short_call():
    """A naked short call: profit capped at the credit, loss genuinely unlimited."""
    return {"id": "sc1", "type": "SHORT_CALL", "max_profit": 198.7, "max_loss": 9001.3,
            "unbounded": True, "unbounded_profit": False, "unbounded_loss": True}


def test_fmt_max_profit_naked_short_shows_the_capped_credit_not_infinity():
    """A naked short's profit is capped at the credit — never render it as ∞."""
    assert st._fmt_max_profit(_naked_short_call()) == "198.70"


def test_fmt_max_loss_naked_short_shows_infinity():
    assert st._fmt_max_loss(_naked_short_call()) == "∞"


def test_fmt_long_call_profit_infinite_loss_capped():
    long_call = {"type": "LONG_CALL", "max_profit": None, "max_loss": 201.3,
                 "unbounded": True, "unbounded_profit": True, "unbounded_loss": False}
    assert st._fmt_max_profit(long_call) == "∞"
    assert st._fmt_max_loss(long_call) == "201.30"


def test_fmt_max_profit_absent_value_is_unknown_not_infinite():
    """max_profit=None does NOT imply unbounded profit.

    ``strategy_scanner._normalize_credit`` leaves max_profit None when a credit
    spread's source ``credit`` is missing — a DEFINED-risk structure with an
    unknown reward. Rendering that as ∞ would claim unlimited profit on a
    capped trade, the same lie this fix removes from the naked-short cell.
    """
    unknown_credit = {"type": "PCS", "max_profit": None, "max_loss": 330.0,
                      "unbounded": False, "unbounded_profit": False,
                      "unbounded_loss": False}
    assert st._fmt_max_profit(unknown_credit) == "—"


def test_fmt_max_profit_legacy_signal_without_side_flags():
    """A cached pre-fix signal has `unbounded` but no `unbounded_profit`.

    The legacy flag is trusted ONLY when max_profit is absent, so a legacy long
    call still reads ∞ while a legacy naked short (which carries its capped
    credit) is fixed rather than trusted.
    """
    legacy_long = {"type": "LONG_CALL", "max_profit": None, "unbounded": True}
    legacy_short = {"type": "SHORT_CALL", "max_profit": 198.7, "unbounded": True}
    assert st._fmt_max_profit(legacy_long) == "∞"
    assert st._fmt_max_profit(legacy_short) == "198.70"


def test_fmt_max_loss_stale_naked_short_still_infinite():
    """A signal cached before `unbounded_loss` existed must not read as capped.

    `unbounded` + a FINITE max_profit can only be a naked short: an
    unbounded-profit long carries max_profit=None, and _normalize_credit's
    unknown-reward case carries unbounded=False. Rendering the margin proxy
    (9001.30) here would present an uncapped loss as a risk cap.
    """
    legacy_short = {"type": "SHORT_CALL", "max_profit": 198.7, "max_loss": 9001.3,
                    "unbounded": True}
    assert st._fmt_max_loss(legacy_short) == "∞"


def test_fmt_max_loss_stale_long_call_stays_capped():
    """A legacy long call's loss IS capped at the debit — don't over-flag it."""
    legacy_long = {"type": "LONG_CALL", "max_profit": None, "max_loss": 201.3,
                   "unbounded": True}
    assert st._fmt_max_loss(legacy_long) == "201.30"


def test_fmt_max_loss_unknown_reward_credit_spread_stays_capped():
    """Defined-risk credit spread with an unknown credit: loss is still capped."""
    unknown_credit = {"type": "PCS", "max_profit": None, "max_loss": 330.0,
                      "unbounded": False}
    assert st._fmt_max_loss(unknown_credit) == "330.00"


def test_strategy_rows_flags_undefined_risk_on_stale_naked_short():
    """The badge must survive a stale cache — it is the risk marker."""
    rows = st.strategy_rows([
        {"id": "stale_short", "type": "SHORT_CALL", "max_profit": 198.7,
         "max_loss": 9001.3, "unbounded": True},
        {"id": "stale_long", "type": "LONG_CALL", "max_profit": None,
         "max_loss": 201.3, "unbounded": True},
        {"id": "unknown_credit", "type": "PCS", "max_profit": None,
         "max_loss": 330.0, "unbounded": False},
    ])
    by_id = {r["id"]: r for r in rows}
    assert by_id["stale_short"]["_undefined_risk"] is True
    assert by_id["stale_short"]["max_loss"] == "∞"
    assert by_id["stale_long"]["_undefined_risk"] is False
    assert by_id["unknown_credit"]["_undefined_risk"] is False


def test_strategy_rows_marks_undefined_risk_only_on_unbounded_loss():
    rows = st.strategy_rows([
        {"id": "a", "type": "SHORT_CALL", "max_profit": 198.7, "max_loss": 9001.3,
         "unbounded": True, "unbounded_profit": False, "unbounded_loss": True},
        {"id": "b", "type": "LONG_CALL", "max_profit": None, "max_loss": 201.3,
         "unbounded": True, "unbounded_profit": True, "unbounded_loss": False},
    ])
    by_id = {r["id"]: r for r in rows}
    assert by_id["a"]["_undefined_risk"] is True    # naked short
    assert by_id["b"]["_undefined_risk"] is False   # long call: risk IS defined
    assert by_id["a"]["_allow_paper"] is False      # already gated, pin it


def test_strategy_rows_naked_short_not_paper_tradeable():
    """A naked short (undefined risk) is NOT paper-tradeable — the gate excludes it."""
    row = st.strategy_rows([{"id": "s1", "symbol": "SPY", "type": "SHORT_CALL",
                             "strategy_label": "Short Call", "bias": "bearish",
                             "legs": [{"kind": "call", "side": "short", "strike": 450}],
                             "net_credit": 250.0, "max_loss": 9999.0, "score": 40,
                             "grade": "C"}])[0]
    assert row["_allow_paper"] is False


def test_strategy_rows_pcs_carries_fields():
    row = st.strategy_rows([_pcs()])[0]
    assert row["id"] == "p1"
    assert row["strategy_label"] == "Put Credit Spread"
    assert row["bias"] == "bullish"
    assert row["debit_credit"] == "+170.00 credit"
    assert row["breakevens"] == "438.30"
    assert row["grade"] == "A"
    assert row["_allow_paper"] is True


def test_strategy_rows_iron_condor():
    row = st.strategy_rows([_iron_condor()])[0]
    assert row["breakevens"] == "378.80 / 421.20"
    assert row["_allow_paper"] is True


def test_strategy_rows_bias_class_mapping():
    rows = {r["id"]: r for r in
            st.strategy_rows([_long_call(), _pcs(), _iron_condor()])}
    assert rows["lc1"]["_bias_class"] == TXT_POS       # bullish
    assert rows["ic1"]["_bias_class"] == TXT_NEUTRAL   # neutral

    bear = _bull_call_debit()
    bear["id"] = "bear1"
    bear["bias"] = "bearish"
    row = st.strategy_rows([bear])[0]
    assert row["_bias_class"] == TXT_NEG               # bearish


def test_strategy_rows_score_class_from_scanner():
    from pages.options import scanner
    row = st.strategy_rows([_pcs()])[0]
    assert row["_score_class"] == scanner.score_zone_class(88.0)


def test_strategy_rows_allow_paper_for_defined_risk_debit():
    # Defined-risk debit structures (long options + debit verticals) are now paper-tradeable.
    assert st.strategy_rows([_long_call()])[0]["_allow_paper"] is True
    assert st.strategy_rows([_bull_call_debit()])[0]["_allow_paper"] is True


def test_strategy_rows_robust_to_missing_keys():
    rows = st.strategy_rows([{"id": "x"}])
    assert rows[0]["id"] == "x"
    assert rows[0]["legs"] == "—"
    assert rows[0]["debit_credit"] == "—"
    assert rows[0]["breakevens"] == "—"


def test_strategy_rows_empty():
    assert st.strategy_rows([]) == []
    assert st.strategy_rows(None) == []


# --- grade_class + grade_reason -------------------------------------------

def test_grade_class_maps_grades():
    from pages.options import theme
    assert st.grade_class("Strong") == theme.TXT_POS
    assert st.grade_class("Good") == theme.TXT_POS
    assert st.grade_class("Marginal") == theme.TXT_WARN
    assert st.grade_class("Weak") == theme.TXT_NEG
    assert st.grade_class("???") == theme.TXT_NEUTRAL


def test_strategy_rows_carry_grade_reason_and_class():
    from pages.options import theme
    row = st.strategy_rows([{"id": "x", "type": "PCS", "grade": "Weak",
                             "grade_reason": "Fails: PoP", "composite_score": 30}])[0]
    assert row["grade_reason"] == "Fails: PoP"
    assert row["_grade_class"] == theme.TXT_NEG


def test_strategy_rows_grade_reason_defaults_empty():
    row = st.strategy_rows([{"id": "y", "type": "PCS", "grade": "Strong",
                             "composite_score": 90}])[0]
    assert row["grade_reason"] == ""
    assert row["_grade_class"] == TXT_POS


# --- detail_signal ---------------------------------------------------------

def test_detail_signal_fills_credit_and_breakeven():
    sig = _pcs()
    out = st.detail_signal(sig)
    assert out["credit"] == 1.70
    assert out["breakeven"] == 438.30
    # input not mutated
    assert "credit" not in sig
    assert "breakeven" not in sig


def test_detail_signal_does_not_fill_credit_from_debit():
    # A debit structure (net_credit None) must NOT show its DEBIT in the green
    # "Credit" tile of the shared detail panel — leave credit unset (→ "—").
    out = st.detail_signal(_long_call())
    assert out.get("credit") is None
    out2 = st.detail_signal(_bull_call_debit())
    assert out2.get("credit") is None


def test_detail_signal_preserves_existing_breakeven():
    sig = dict(_pcs(), breakeven=999.0)
    out = st.detail_signal(sig)
    assert out["breakeven"] == 999.0


def test_detail_signal_handles_empty_breakevens():
    sig = dict(_pcs(), breakevens=[])
    out = st.detail_signal(sig)
    assert out.get("breakeven") is None


def test_short_exp_formats_and_handles_missing():
    assert st._short_exp("2026-10-28") == "10/28"
    assert st._short_exp("") == "—"
    assert st._short_exp(None) == "—"


def test_columns_include_exp_and_dte():
    fields = [c["field"] for c in st.strategy_columns()]
    assert "expiration" in fields and "dte" in fields


def test_rows_carry_exp_and_dte():
    row = st.strategy_rows([{"id": "x", "type": "PCS", "expiration": "2026-10-28",
                             "dte": 120, "composite_score": 50}])[0]
    assert row["expiration"] == "2026-10-28"
    assert row["dte"] == 120


# --- signed net cost --------------------------------------------------------
# UNITS: strategy_scanner.payoff_metrics emits net_debit/net_credit in
# per-CONTRACT dollars (``net * _CONTRACT_MULT``, _CONTRACT_MULT = 100.0), always
# POSITIVE, using None to mean "this structure is the other side". ``net_cost``
# is normalized to PER-SHARE dollars — the scale the ``credit`` field and
# detail.money_per_contract already use — so a $240 long call cannot render as
# $24,000.

def test_detail_signal_carries_debit_as_negative_net_cost():
    out = st.detail_signal({"net_debit": 240.0})
    assert out["credit"] is None          # still not mislabelled as a credit
    assert out["net_cost"] == -2.40


def test_detail_signal_credit_is_positive_net_cost():
    out = st.detail_signal({"net_credit": 155.0})
    assert out["net_cost"] == 1.55


def test_detail_signal_net_cost_from_per_share_source_credit():
    # A scanner credit spread carries the per-share ``credit`` and no net_*.
    assert st.detail_signal({"credit": 1.55})["net_cost"] == 1.55


def test_detail_signal_net_cost_absent_when_nothing_priced():
    assert st.detail_signal({"type": "PCS"})["net_cost"] is None


def test_detail_signal_credit_from_net_credit_is_per_share():
    # A NATIVELY-built naked short carries no source ``credit`` (only the adapted
    # credit families preserve one), so ``credit`` is filled from ``net_credit``
    # — which payoff_metrics emits in per-CONTRACT dollars. detail.py's stated
    # convention is that every adapter hands it PER-SHARE, and it renders credit
    # through money_per_contract (x100), so an unnormalized fill double-scales.
    out = st.detail_signal({"type": "SHORT_PUT", "net_credit": 155.0,
                            "net_debit": None})
    assert out["credit"] == 1.55
    # and it stays consistent with the net_cost normalized alongside it
    assert out["net_cost"] == 1.55


def test_detail_signal_max_loss_is_per_share():
    # Same unit collision, second field. _normalize_credit scales the source
    # max_loss to per-CONTRACT ("x100 here" — strategy_scanner.py:320) and
    # payoff_metrics builds it that way natively, but the OTHER three detail-panel
    # sources are per-share: the raw scanner signal (scanner_engine.py:57),
    # paper's _max_loss_per_share, and captured's entry_max_loss (recorded
    # straight off a scanner signal). The panel renders it via money_per_contract.
    assert st.detail_signal(_pcs())["max_loss"] == 3.30
    assert st.detail_signal(_long_call())["max_loss"] == 2.50


def test_detail_signal_max_loss_absent_stays_absent():
    assert st.detail_signal({"type": "PCS"}).get("max_loss") is None


def test_detail_signal_does_not_mutate_its_input():
    sig = {"net_debit": 240.0}
    st.detail_signal(sig)
    assert sig == {"net_debit": 240.0}


# --- legs cell: shares, calendars, multi-lot legs --------------------------

def test_legs_summary_prints_a_share_lot():
    legs = [{"kind": "stock", "side": "long", "strike": None, "qty": 1},
            {"kind": "call", "side": "short", "strike": 105.0, "expiration": "2026-10-16"}]
    assert st.legs_summary(legs) == "L 100 shares / S 105.00C"


def test_legs_summary_dates_only_a_leg_on_a_LATER_expiry():
    legs = [{"kind": "call", "side": "short", "strike": 100.0, "expiration": "2026-10-16"},
            {"kind": "call", "side": "long", "strike": 100.0, "expiration": "2026-11-13"}]
    assert st.legs_summary(legs) == "S 100.00C / L 100.00C 2026-11-13"


def test_legs_summary_single_expiry_is_unchanged():
    legs = [{"kind": "put", "side": "short", "strike": 445.0, "expiration": "2026-10-16"},
            {"kind": "put", "side": "long", "strike": 440.0, "expiration": "2026-10-16"}]
    assert st.legs_summary(legs) == "S 445.00P / L 440.00P"


def test_legs_summary_shows_a_multi_lot_butterfly_body():
    legs = [{"kind": "call", "side": "long", "strike": 95.0, "expiration": "2026-10-16", "qty": 1},
            {"kind": "call", "side": "short", "strike": 100.0, "expiration": "2026-10-16", "qty": 2},
            {"kind": "call", "side": "long", "strike": 105.0, "expiration": "2026-10-16", "qty": 1}]
    assert st.legs_summary(legs) == "L 95.00C / S 2×100.00C / L 105.00C"


def test_legs_summary_share_lots_scale_with_qty():
    legs = [{"kind": "stock", "side": "long", "strike": None, "qty": 2}]
    assert st.legs_summary(legs) == "L 200 shares"


def test_finder_offers_the_calculators_eight_groups():
    from pages.options import finder_view
    groups = dict(finder_view.GROUPS)
    assert list(groups) == [
        "DIRECTIONAL", "VERTICAL", "NEUTRAL", "STRADDLE", "BUTTERFLY", "CALENDAR", "STOCK",
        "RATIO"]
    assert groups["STRADDLE"] == "Straddles & strangles"
    assert groups["STOCK"] == "Stock + options"
    assert groups["RATIO"] == "Ratio spreads"


def test_finder_new_group_labels_are_the_calculators_group_names():
    from pages.options import finder_view
    from pages.options.strategies import STRATEGY_GROUPS
    groups = dict(finder_view.GROUPS)
    calc_names = {name for name, _codes in STRATEGY_GROUPS}
    for code in ("STRADDLE", "CALENDAR", "STOCK", "RATIO"):
        assert groups[code] in calc_names
    # The Calculator splits the Finder's one group into two.
    assert groups["BUTTERFLY"] == "Butterflies & condors"
    assert {"Butterflies", "Condors"} <= calc_names


def test_legs_summary_nan_qty_renders_as_one_lot_without_raising():
    legs = [{"kind": "stock", "side": "long", "strike": None, "qty": float("nan")},
            {"kind": "call", "side": "short", "strike": 100.0,
             "expiration": "2026-10-16", "qty": float("nan")}]
    assert st.legs_summary(legs) == "L 100 shares / S 100.00C"


def test_legs_summary_string_qty_renders_as_one_lot_without_raising():
    legs = [{"kind": "stock", "side": "long", "strike": None, "qty": "two"},
            {"kind": "call", "side": "short", "strike": 100.0,
             "expiration": "2026-10-16", "qty": "two"}]
    assert st.legs_summary(legs) == "L 100 shares / S 100.00C"


def test_legs_summary_later_dated_multi_lot_leg_carries_both():
    legs = [{"kind": "call", "side": "long", "strike": 100.0, "expiration": "2026-10-16", "qty": 1},
            {"kind": "call", "side": "short", "strike": 100.0, "expiration": "2026-11-13", "qty": 2}]
    assert st.legs_summary(legs) == "L 100.00C / S 2×100.00C 2026-11-13"


def test_legs_summary_undated_leg_gets_no_date_and_does_not_move_the_front():
    legs = [{"kind": "call", "side": "short", "strike": 100.0, "expiration": "2026-10-16"},
            {"kind": "put", "side": "long", "strike": 95.0, "expiration": None},
            {"kind": "call", "side": "long", "strike": 100.0, "expiration": "2026-11-13"}]
    assert st.legs_summary(legs) == "S 100.00C / L 95.00P / L 100.00C 2026-11-13"



def test_paper_button_on_butterfly_but_not_straddles_calendars_or_shares():
    rows = {r["id"]: r for r in st.strategy_rows([
        {"id": "a", "type": "BUTTERFLY_CALL"}, {"id": "b", "type": "CALENDAR_CALL"},
        {"id": "c", "type": "COVERED_CALL"}, {"id": "d", "type": "IRON_BUTTERFLY"},
        {"id": "e", "type": "LONG_STRADDLE"}, {"id": "f", "type": "SHORT_STRANGLE"}])}
    assert rows["a"]["_allow_paper"] is True
    assert not any(rows[k]["_allow_paper"] for k in "bcdef")    # e, f: D1


# --- detail panel end to end: shares, calendars, flies, every breakeven -----
# Shaped like strategy_scanner._assemble output: legs from _stock_leg/_leg_from,
# ``expiration`` the FRONT expiry, net_debit/net_credit/max_loss per CONTRACT.

def _finder_leg(kind, side, strike, exp, qty=1, mark=2.0):
    return {"kind": kind, "side": side, "strike": strike, "expiration": exp,
            "qty": qty, "mark": mark, "delta": 0.3, "theta": -0.05, "vega": 0.1,
            "gamma": 0.01, "iv": 25.0, "bid": mark - 0.05, "ask": mark + 0.05,
            "volume": 100, "oi": 1000}


def _finder_signal(stype, family, label, bias, legs, *, net_debit=None,
                   net_credit=None, max_profit=None, max_loss=None, breakevens=()):
    exps = [l["expiration"] for l in legs if l.get("expiration")]
    return {"id": f"XYZ_{stype}", "symbol": "XYZ", "type": stype, "family": family,
            "strategy_label": label, "bias": bias, "legs": legs,
            "expiration": min(exps), "dte": 33, "net_debit": net_debit,
            "net_credit": net_credit, "max_profit": max_profit, "max_loss": max_loss,
            "breakevens": list(breakevens), "unbounded": False,
            "unbounded_profit": False, "unbounded_loss": False,
            "capital": max_loss, "commission": 1.30, "rr": None, "net_delta": 0.7,
            "net_theta": 0.02, "net_vega": -0.1, "net_gamma": -0.01, "pop_pct": 55.0,
            "underlying_price": 538.2}


def _covered_call():
    stock = {"kind": "stock", "side": "long", "strike": None, "expiration": None,
             "qty": 1, "mark": 538.2, "delta": 1.0, "theta": 0.0, "vega": 0.0,
             "gamma": 0.0, "iv": 0.0}
    return _finder_signal("COVERED_CALL", "DIRECTIONAL", "Covered Call", "bullish",
                          [stock, _finder_leg("call", "short", 545.0, "2026-10-16",
                                              mark=2.04)],
                          net_debit=53616.0, max_profit=684.0, max_loss=53616.0,
                          breakevens=[536.16])


def _calendar():
    return _finder_signal("CALENDAR_CALL", "NEUTRAL", "Call Calendar", "neutral",
                          [_finder_leg("call", "short", 100.0, "2026-10-16", mark=2.1),
                           _finder_leg("call", "long", 100.0, "2026-11-13", mark=3.4)],
                          net_debit=130.0, max_profit=210.0, max_loss=130.0,
                          breakevens=[96.5, 104.1])


def _butterfly():
    return _finder_signal("BUTTERFLY_CALL", "BUTTERFLY", "Call Butterfly", "neutral",
                          [_finder_leg("call", "long", 95.0, "2026-10-16", mark=6.0),
                           _finder_leg("call", "short", 100.0, "2026-10-16", qty=2,
                                       mark=2.8),
                           _finder_leg("call", "long", 105.0, "2026-10-16", mark=0.9)],
                          net_debit=130.0, max_profit=370.0, max_loss=130.0,
                          breakevens=[96.3, 103.7])


def test_detail_signal_passes_every_breakeven():
    from pages.options import detail
    out = st.detail_signal(_calendar())
    assert detail.breakevens(out["breakeven"]) == [96.5, 104.1]
    assert detail.breakeven_text(out["breakeven"]) == "$96.50 / $104.10"
    ic = st.detail_signal(_iron_condor())
    assert detail.breakeven_text(ic["breakeven"]) == "$378.80 / $421.20"


def test_detail_signal_single_breakeven_stays_a_number():
    assert st.detail_signal(_covered_call())["breakeven"] == 536.16


def test_detail_signal_skips_a_non_numeric_breakeven():
    from pages.options import detail
    out = st.detail_signal(dict(_calendar(), breakevens=[96.5, None, "x", float("nan"), True, 104.1]))
    assert detail.breakevens(out["breakeven"]) == [96.5, 104.1]


def test_panel_covered_call_shows_shares_and_per_position_money():
    from pages.options import detail
    s = st.detail_signal(_covered_call())
    assert detail.contract_lines(s) == ["Buy 100 shares", "Sell 545.00 C"]
    assert detail.expiry_caption(s) == "Expiry 2026-10-16"
    assert detail.cost_row(s) == ("Debit", "$53,616.00 per position")
    assert detail.money_for(s, s["max_loss"]) == "$53,616.00 per position"


def test_panel_calendar_dates_each_leg_and_drops_the_single_exp():
    from pages.options import detail
    s = st.detail_signal(_calendar())
    assert detail.contract_lines(s) == ["Sell 100.00 C  2026-10-16",
                                        "Buy 100.00 C  2026-11-13"]
    assert detail.expiry_caption(s) is None
    assert detail.cost_row(s) == ("Debit", "$130.00 per contract")


def test_panel_butterfly_body_uses_the_tables_quantity_marker():
    from pages.options import detail
    s = st.detail_signal(_butterfly())
    assert detail.contract_lines(s) == ["Buy 95.00 C  /  Sell 2× 100.00 C  /  Buy 105.00 C"]
    assert detail.expiry_caption(s) == "Expiry 2026-10-16"
    assert detail.breakeven_text(s["breakeven"]) == "$96.30 / $103.70"


def _backspread(kind="call"):
    far = 103.0 if kind == "call" else 97.0
    return {"id": f"T_{kind}", "symbol": "T", "type": f"{kind.upper()}_BACKSPREAD",
            "family": "VOLATILITY", "group": "RATIO",
            "strategy_label": f"{kind.title()} Backspread",
            "bias": "bullish" if kind == "call" else "bearish",
            "legs": [{"kind": kind, "side": "short", "strike": 100.0,
                      "expiration": "2026-11-06", "qty": 1, "mark": 2.1},
                     {"kind": kind, "side": "long", "strike": far,
                      "expiration": "2026-11-06", "qty": 2, "mark": 0.85}],
            "expiration": "2026-11-06", "dte": 9, "net_credit": 40.0,
            "net_debit": None, "max_profit": None, "max_loss": 263.9,
            "unbounded_profit": kind == "call", "unbounded_loss": False,
            "breakevens": [100.4, 105.6], "pop_pct": 65.0, "rr": None,
            "composite_score": 60.0, "grade": "Good"}


def test_a_backspread_row_reads_its_two_for_one_legs():
    row = st.strategy_rows([_backspread()])[0]
    assert row["legs"] == "S 100.00C / L 2×103.00C"
    assert row["strategy_label"] == "Call Backspread"
    assert row["debit_credit"] == "+40.00 credit"


def test_a_backspread_is_never_offered_to_the_paper_ledger():
    """The Ledger's credit path books two-strike spreads of EQUAL quantity. A
    1x2 booked there would be recorded as a plain credit spread."""
    for kind in ("call", "put"):
        row = st.strategy_rows([_backspread(kind)])[0]
        assert row["_allow_paper"] is False, kind
        assert row["_undefined_risk"] is False, kind
