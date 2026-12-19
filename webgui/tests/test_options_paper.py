"""Tests for the Paper Trades page (Tier-3 reader).

The ledger read (``paper_trader.get_all_trades``) and the close/delete/
delete-all/analyze actions moved to ``services/options_svc/compute`` +
``handlers`` — see that service's tests. The page now only reads the ledger view
from the Redis bus and enqueues lifecycle commands, so it must import NO engine /
proxy / scoring code. The pure transforms (``paper_rows``/``synth_from_trade``/
``_strikes``) stay on the page and are unit-tested here.
"""
from pages.options.theme import NEG_HEX, NEUTRAL_HEX, POS_HEX, WARN_HEX  # noqa: F401
import inspect

import bus_client
import pytest
from pages.options import detail, paper

TRADE = {
    "trade_id": "T1", "symbol": "SPY", "strategy": "PCS", "status": "OPEN",
    "quantity": 2, "entry_credit": 0.34, "entry_credit_total": 68.0,
    "max_loss_total": 932.0, "realized_pnl": None,
    "entry_time": "2026-06-10T10:00:00+00:00", "expiration": "2026-06-19",
    "short_strike": 450, "long_strike": 445,
}


def test_paper_columns_have_keys():
    fields = {c["field"] for c in paper.paper_columns()}
    assert {"symbol", "strategy", "quantity", "status", "pnl"} <= fields


def test_paper_columns_carry_no_currency_sign():
    """The older rename this test was written for: Credit$/Risk$/P/L$ dropped
    the '$' because dollars are implied by the values. The three labels have
    moved on since (see the column tests at the foot of this file), but that
    point has not — a unit belongs in a header only when the cell would be
    ambiguous without it, which is why the Opportunity Board's "Net premium $M"
    keeps one and these do not."""
    labels = [c["label"] for c in paper.paper_columns()]
    assert not [lbl for lbl in labels if "$" in lbl]


def test_paper_rows_latest_first():
    """Default order is newest entry_time on top."""
    trades = [
        {"trade_id": "old", "symbol": "A", "entry_time": "2026-06-01T09:00:00"},
        {"trade_id": "new", "symbol": "B", "entry_time": "2026-06-10T09:00:00"},
        {"trade_id": "mid", "symbol": "C", "entry_time": "2026-06-05T09:00:00"},
    ]
    assert [r["id"] for r in paper.paper_rows(trades)] == ["new", "mid", "old"]


def test_paper_rows_pnl_open_uses_unrealized():
    t = {"trade_id": "o", "status": "OPEN", "unrealized_pnl": 123.4, "realized_pnl": None}
    assert paper.paper_rows([t])[0]["pnl"] == 123.4


def test_paper_rows_pnl_closed_uses_realized():
    t = {"trade_id": "c", "status": "CLOSED", "realized_pnl": -50.0, "unrealized_pnl": 999}
    assert paper.paper_rows([t])[0]["pnl"] == -50.0


def test_paper_rows_pnl_none_when_open_unpriced():
    t = {"trade_id": "u", "status": "OPEN", "realized_pnl": None}
    assert paper.paper_rows([t])[0]["pnl"] is None


def test_pnl_color():
    assert paper.pnl_color(10) == f"{POS_HEX}"
    assert paper.pnl_color(-10) == f"{NEG_HEX}"
    assert paper.pnl_color(0) == f"{NEUTRAL_HEX}"
    assert paper.pnl_color(None) == f"{NEUTRAL_HEX}"


def test_pnl_class():
    # Paper's neutral is the theme's grey (NOT '' like captured) for 0 / None.
    assert paper.pnl_class(10) == f"text-[{POS_HEX}]"
    assert paper.pnl_class(-10) == f"text-[{NEG_HEX}]"
    assert paper.pnl_class(0) == f"text-[{NEUTRAL_HEX}]"
    assert paper.pnl_class(None) == f"text-[{NEUTRAL_HEX}]"


def test_verdict_class():
    assert paper.verdict_class("TAKE PROFIT") == f"bg-[{POS_HEX}]"
    assert paper.verdict_class("hold") == f"bg-[{WARN_HEX}]"
    assert paper.verdict_class("CLOSE") == f"bg-[{NEG_HEX}]"
    assert paper.verdict_class("—") == f"bg-[{NEUTRAL_HEX}]"


def test_paper_rows_stamp_pnl_class():
    t = {"trade_id": "o", "status": "OPEN", "unrealized_pnl": 12.0}
    assert paper.paper_rows([t])[0]["_pnl_class"] == f"text-[{POS_HEX}]"


# ── Analyze popup helpers ────────────────────────────────────────────────────
def test_verdict_color():
    assert paper.verdict_color("TAKE PROFIT") == f"{POS_HEX}"
    assert paper.verdict_color("hold") == f"{WARN_HEX}"
    assert paper.verdict_color("CLOSE") == f"{NEG_HEX}"
    assert paper.verdict_color("—") == f"{NEUTRAL_HEX}"
    assert paper.verdict_color(None) == f"{NEUTRAL_HEX}"


def test_analyze_popup_rows_builds_available_metrics():
    res = {"metrics": {"unrealized_pnl": 120.5, "unrealized_pnl_pct": 33.0,
                       "underlying_now": 515.76, "dte_remaining": 6,
                       "target_pct": 65.0, "breakeven": 510.0}}
    rows = paper.analyze_popup_rows(res)
    by_label = {r[0]: r[1] for r in rows}
    assert by_label["Unrealized P/L"] == "+120.50"
    assert by_label["% of max profit"] == "+33.00%"
    assert by_label["Current price"] == "515.76"
    assert by_label["DTE remaining"] == "6"
    assert by_label["Profit target"] == "65.00%"
    assert by_label["Breakeven"] == "510.00"
    # P/L row carries a green color for a profit.
    pnl_row = next(r for r in rows if r[0] == "Unrealized P/L")
    assert pnl_row[2] == f"{POS_HEX}"


def test_analyze_popup_rows_skips_absent_metrics():
    assert paper.analyze_popup_rows({}) == []
    assert paper.analyze_popup_rows({"metrics": {"unrealized_pnl": None}}) == []


def test_paper_rows_maps_and_keeps_id():
    rows = paper.paper_rows([TRADE])
    assert rows[0]["id"] == "T1"
    assert rows[0]["symbol"] == "SPY"
    assert rows[0]["quantity"] == 2


def test_paper_rows_handles_missing():
    rows = paper.paper_rows([{"trade_id": "T2"}])
    assert rows[0]["id"] == "T2"


def test_paper_rows_entry_time_drops_iso_t():
    # "2026-06-10T10:00:00+00:00" -> "2026-06-10 10:00:00" (no 'T', seconds only).
    assert paper.paper_rows([TRADE])[0]["entry_time"] == "2026-06-10 10:00:00"
    assert paper.paper_rows([{"trade_id": "X"}])[0]["entry_time"] == ""


def test_paper_columns_hide_id_but_row_keeps_it():
    # trade_id is internal (row_key + lookups) and must NOT be a visible column.
    assert "trade_id" not in {c["field"] for c in paper.paper_columns()}
    assert paper.paper_rows([TRADE])[0]["trade_id"] == "T1"   # still on the row


def test_strikes_iron_condor_vs_spread():
    assert paper._strikes(TRADE) == "450.00/445.00"
    ic = {"strategy": "IC", "short_strike": 450, "long_strike": 445,
          "call_short": 460, "call_long": 465}
    assert paper._strikes(ic) == "P 450.00/445.00 C 460.00/465.00"


def test_strikes_debit_legs():
    long_call = {"strategy": "LONG_CALL", "direction": "DEBIT",
                 "legs": [{"kind": "call", "side": "long", "strike": 450}]}
    assert paper._strikes(long_call) == "L 450.00C"
    debit_spread = {"strategy": "BULL_CALL", "direction": "DEBIT",
                    "legs": [{"kind": "call", "side": "long", "strike": 100},
                             {"kind": "call", "side": "short", "strike": 105}]}
    assert paper._strikes(debit_spread) == "L 100.00C / S 105.00C"
    # a debit trade with no legs falls back to "—" (None-safe, no crash)
    assert paper._strikes({"strategy": "LONG_CALL", "direction": "DEBIT"}) == "—"


def test_synth_from_trade_for_detail():
    s = paper.synth_from_trade(TRADE)
    assert s["type"] == "PCS"
    assert s["credit"] == 0.34
    assert s["id"] == "T1"
    assert s["short_strike"] == 450


# ── Calculated-field mapping (the detail panel reads these) ──────────────────
import datetime as _dt  # noqa: E402

RICH_TRADE = {
    "trade_id": "T9", "symbol": "INTC", "strategy": "PCS", "trade_type": "0-DTE",
    "expiration": "2030-01-01", "short_strike": 130.0, "long_strike": 129.0,
    "width": 1.0, "entry_credit": 0.55, "max_loss_total": 45.0,
    "breakeven": "129.45",            # stored as a STRING by paper_trader
    "short_delta": -0.5, "net_theta": -0.016, "entry_vega": 0.2,
    "underlying_at_entry": 129.06,
}


def test_synth_maps_stored_calculated_fields():
    s = paper.synth_from_trade(RICH_TRADE)
    # The breakeven is passed through as STORED (a string) rather than coerced --
    # see test_synth_preserves_iron_condor_breakeven_string. What matters is that
    # it renders, so assert on the rendered text, which holds for either shape.
    assert detail.breakeven_text(s["breakeven"]) == "$129.45"
    assert s["short_delta"] == -0.5
    assert s["net_theta"] == -0.016
    assert s["net_vega"] == -0.2             # reconstructed from -entry_vega
    assert s["underlying_price"] == 129.06
    assert s["width"] == 1.0


def test_synth_computes_live_dte_from_expiration():
    s = paper.synth_from_trade(RICH_TRADE)
    assert s["dte"] == (_dt.date(2030, 1, 1) - _dt.date.today()).days


def test_synth_pop_from_short_delta():
    # PoP ≈ (1 − |short delta|) × 100
    assert paper.synth_from_trade(RICH_TRADE)["pop_pct"] == 50.0


def test_synth_pop_none_when_delta_absent_or_zero():
    # short_delta == 0 is the stored default for a signal that lacked delta —
    # must NOT become a false 100% PoP.
    assert paper.synth_from_trade({"symbol": "X", "short_delta": 0})["pop_pct"] is None
    assert paper.synth_from_trade({"symbol": "X"})["pop_pct"] is None


def test_synth_breakeven_junk_renders_an_em_dash():
    # Unparseable / absent breakevens must not fabricate a number. The adapter no
    # longer coerces (see below), so the em-dash now comes from breakeven_text.
    for stored in ("", "n/a", None):
        s = paper.synth_from_trade({"symbol": "X", "breakeven": stored})
        assert detail.breakeven_text(s["breakeven"]) == "—"
    assert paper.synth_from_trade({"symbol": "X"})["breakeven"] is None


def test_synth_preserves_iron_condor_breakeven_string():
    """An iron condor stores BOTH breakevens as "put/call" (scanner_engine.py:1069).

    ``detail.breakevens`` parses that shape, but the adapter used to run the value
    through a bare ``float()`` first -- which RAISES on the slash, so ``_num``
    returned None and the value was destroyed before the slash-aware formatter ever
    saw it. Every IC paper trade therefore showed "Breakeven: —" even after the
    panel itself was fixed.
    """
    s = paper.synth_from_trade({"symbol": "SPX", "strategy": "IC",
                                "breakeven": "5900.5/6010.2"})
    assert detail.breakeven_text(s["breakeven"]) == "$5,900.50 / $6,010.20"


def test_synth_preserves_plain_float_breakeven():
    # The credit-spread shape (a real float, not a string) must be unaffected.
    s = paper.synth_from_trade({"symbol": "SPY", "breakeven": 398.45})
    assert detail.breakeven_text(s["breakeven"]) == "$398.45"


# ── DEBIT trades carry their strikes ONLY in ``legs`` ────────────────────────
# paper_trader._create_debit_trade (paper_trader.py:80) stores short_strike /
# long_strike / width as None and puts the real strikes in ``legs`` -- lowercase
# {kind, side, strike, expiration, qty}, straight off strategy_scanner._leg_from.
DEBIT_TRADE = {
    "trade_id": "T7", "symbol": "SPY", "strategy": "BULL_CALL", "status": "OPEN",
    "trade_type": "SWING", "direction": "DEBIT", "expiration": "2030-03-15",
    "quantity": 1, "entry_credit": -3.20,
    "short_strike": None, "long_strike": None, "width": None,
    "legs": [{"kind": "call", "side": "long", "strike": 400.0,
              "expiration": "2030-03-15", "qty": 1},
             {"kind": "call", "side": "short", "strike": 410.0,
              "expiration": "2030-03-15", "qty": 1}],
}


def test_synth_carries_legs_so_a_debit_trade_shows_its_contract():
    """Without ``legs`` the contract card vanishes entirely for a debit trade.

    ``contract_lines`` prefers ``legs`` and falls back to short_strike/long_strike
    -- both of which a debit trade stores as None -- so an adapter that dropped
    ``legs`` left it nothing to render, and the one card that answers "what am I
    holding" disappeared for exactly the trades whose strikes live nowhere else.
    """
    s = paper.synth_from_trade(DEBIT_TRADE)
    assert detail.contract_lines(s) == ["Buy 400.00 C  /  Sell 410.00 C"]


def test_synth_long_put_single_leg():
    s = paper.synth_from_trade({"symbol": "SPY", "strategy": "LONG_PUT",
                                "direction": "DEBIT", "expiration": "2030-03-15",
                                "short_strike": None, "long_strike": None,
                                "legs": [{"kind": "put", "side": "long",
                                          "strike": 231.0, "qty": 1}]})
    assert detail.contract_lines(s) == ["Buy 231.00 P"]


def test_synth_credit_spread_keeps_the_strike_key_fallback():
    # A credit spread carries no legs at all; the strike-key path must be intact.
    s = paper.synth_from_trade(TRADE)
    assert not s.get("legs")
    assert detail.contract_lines(s) == ["Sell 450.00 P  /  Buy 445.00 P"]


def test_synth_max_loss_is_per_share_not_whole_position():
    # max_loss_total is max_loss * quantity * 100 (paper_trader.py:117).
    # With qty=3 and a $3.45/share max loss, the stored total is $1035.
    trade = {"symbol": "SPY", "entry_credit": 1.55, "max_loss_total": 1035.0,
             "quantity": 3, "expiration": "2099-01-15"}
    s = paper.synth_from_trade(trade)
    # credit is per-share, so max_loss must be per-share too.
    assert s["max_loss"] == pytest.approx(3.45)
    assert s["credit"] == pytest.approx(1.55)


def test_synth_max_loss_prefers_stored_per_share_over_division():
    # The ledger persists the exact per-share max loss as ``max_loss_per``
    # (a real column). It must win over reconstructing the value from the
    # whole-position total -- the totals here DISAGREE on purpose, so this
    # fails loudly if the precedence is ever reversed.
    trade = {"symbol": "SPY", "entry_credit": 1.55, "max_loss_per": 3.45,
             "max_loss_total": 9999.0, "quantity": 3, "expiration": "2099-01-15"}
    assert paper.synth_from_trade(trade)["max_loss"] == pytest.approx(3.45)


def test_synth_max_loss_per_share_survives_missing_quantity():
    # With the exact per-share value stored there is nothing to reconstruct,
    # so a missing quantity must NOT degrade the row to None.
    trade = {"symbol": "SPY", "entry_credit": 1.55, "max_loss_per": 3.45,
             "max_loss_total": 1035.0, "expiration": "2099-01-15"}
    assert paper.synth_from_trade(trade)["max_loss"] == pytest.approx(3.45)


def test_synth_max_loss_none_when_quantity_missing():
    # Without quantity the total cannot be reduced to per-share. Better to show
    # nothing than a figure that is wrong by a factor of the position size.
    trade = {"symbol": "SPY", "entry_credit": 1.55, "max_loss_total": 1035.0,
             "expiration": "2099-01-15"}
    assert paper.synth_from_trade(trade)["max_loss"] is None


def test_merge_detail_overlays_non_none_only():
    base = {"short_delta": None, "breakeven": 1.0, "x": 5}
    merged = paper.merge_detail(base, {"short_delta": -0.3, "breakeven": None, "y": 9})
    assert merged["short_delta"] == -0.3     # live value overlaid
    assert merged["breakeven"] == 1.0        # None in detail does NOT clobber base
    assert merged["x"] == 5 and merged["y"] == 9
    assert base["short_delta"] is None       # base not mutated


def test_merge_detail_none_or_empty_returns_base_copy():
    assert paper.merge_detail({"a": 1}, None) == {"a": 1}
    assert paper.merge_detail({"a": 1}, {}) == {"a": 1}


def test_paper_columns_have_no_actions_column():
    """The row's actions moved into the detail panel's footer (the 2026-09-19
    standard), so the per-row icon column is gone."""
    assert "actions" not in {c["field"] for c in paper.paper_columns()}


def test_synth_from_trade_is_em_payload_compatible():
    from pages.options import handoff
    trade = {"trade_id": "t1", "strategy": "PCS", "symbol": "SPY",
             "expiration": "2026-07-18", "short_strike": 540, "long_strike": 535}
    payload = handoff.signal_to_em_payload(paper.synth_from_trade(trade))
    assert payload["symbol"] == "SPY"
    assert payload["legs"][0] == {"strike": 540.0, "option_type": "put", "side": "short"}


def test_render_callable():
    assert callable(paper.render)


def test_page_imports_no_engine_or_proxy():
    """Regression: the Tier-3 page must not pull in engine / proxy / scoring code."""
    for attr in ("proxy", "paper_trader", "trade_analyzer", "OPTIONS_SCANNER", "sys"):
        assert not hasattr(paper, attr), f"paper.py still references {attr}"
    # Also guard the literal import lines so the strings never creep back.
    src = inspect.getsource(paper)
    for forbidden in ("paper_trader", "trade_analyzer", "OPTIONS_SCANNER",
                      "import proxy", "import sys"):
        assert forbidden not in src, f"paper.py must not reference {forbidden!r}"


def test_render_graceful_empty_cache():
    """render() must paint without crashing when the bus cache is empty
    (options service cold) — the Tier-3 graceful-empty path."""
    from nicegui import ui

    bus_client.reset()  # fresh empty fakeredis cache (no service writes)
    assert bus_client.read("options:paper_trades") is None  # confirm empty
    with ui.card():
        paper.render()  # must not raise


def test_status_badge_class():
    from pages.options import paper, theme
    assert paper.status_badge_class("OPEN") == theme.BADGE_ACCENT
    assert paper.status_badge_class("open") == theme.BADGE_ACCENT
    assert paper.status_badge_class("EXPIRED") == theme.BADGE_MUTED
    assert paper.status_badge_class("CLOSED") == theme.BADGE_MUTED
    assert paper.status_badge_class(None) == theme.BADGE_MUTED


def test_vega_sign_round_trips_through_storage():
    # paper_trader.py:123 stores entry_vega = -signal["net_vega"], so the
    # adapter's -entry_vega recovers the ORIGINAL net_vega exactly. This test
    # exists to fail loudly if either side flips independently.
    original_net_vega = -0.20
    stored_entry_vega = -original_net_vega          # what paper_trader writes
    s = paper.synth_from_trade({"symbol": "SPY", "entry_vega": stored_entry_vega,
                                "expiration": "2099-01-15"})
    assert s["net_vega"] == pytest.approx(original_net_vega)


# ── column labels name the reading, not the field ────────────────────────────
def test_column_labels_say_what_the_cell_holds():
    labels = [c["label"] for c in paper.paper_columns()]
    assert labels == ["Symbol", "Strategy", "Strikes", "Expiry", "Contracts",
                      "Entry", "Max loss", "P/L", "Stop", "Stop rule", "Target",
                      "Status", "Opened"]


def test_the_entry_column_is_not_called_Credit():
    """``entry_credit_total`` stores a DEBIT trade's debit as a NEGATIVE credit,
    so "Credit" contradicted the sign in the cell for half the book. "Entry"
    lets the sign carry credit-vs-debit, which is what it already does — and it
    is /desk's word for the same quantity."""
    labels = {c["name"]: c["label"] for c in paper.paper_columns()}
    assert labels["entry_credit_total"] == "Entry"
    assert "Credit" not in set(labels.values())


def test_the_freed_name_did_not_leave_two_columns_called_Entry():
    """The rename is a SWAP: ``entry_time`` held "Entry" and moves to "Opened",
    which is the better word for a timestamp regardless."""
    labels = {c["name"]: c["label"] for c in paper.paper_columns()}
    assert labels["entry_time"] == "Opened"
    assert [lbl for lbl in labels.values()].count("Entry") == 1


def test_max_loss_names_the_quantity_it_holds():
    labels = {c["name"]: c["label"] for c in paper.paper_columns()}
    assert labels["max_loss_total"] == "Max loss"
    assert "Risk" not in set(labels.values())


def test_the_pnl_column_is_NOT_renamed_to_open_pnl():
    """/desk renamed its UNREALIZED column to OPEN P/L, and copying that here
    would be wrong: ``trade_pnl`` returns REALIZED for a closed trade, so half
    these rows are not open at all."""
    labels = {c["name"]: c["label"] for c in paper.paper_columns()}
    assert labels["pnl"] == "P/L"


def test_strategy_and_contracts_are_spelled_out_here():
    """The standing rule is to spell out casual shortenings. The Desk's old
    Positions panel abbreviated these two (STRAT, QTY) because its grid tracks
    were label-bound; that panel is gone and this ``ui.table`` never had the
    limit, so the whole words are the app's only spelling."""
    labels = set(c["label"] for c in paper.paper_columns())
    assert {"Strategy", "Contracts"} <= labels
    assert not {"STRAT", "QTY", "Strat", "Qty"} & labels


def test_the_ledger_help_calls_the_columns_what_the_screen_calls_them():
    import page_help
    text = page_help.HELP_MD["/options/paper"]
    for want in ("Entry", "Max loss", "Opened", "Close trade"):
        assert want in text, want
    # The old words, and the one that was WRONG for half the book.
    for gone in ("strikes, credit, max loss", "**Close** records"):
        assert gone not in text, gone


def test_the_ledger_help_says_where_the_buttons_are_and_that_deleting_asks_first():
    """Two facts the page changed under the reader on 2026-09-19: the row's
    buttons moved into the detail panel, and both deletes now ask first - a new
    step, and the one a reader meets by surprise."""
    import page_help
    text = page_help.HELP_MD["/options/paper"]
    assert "detail panel" in text
    for want in ("Expected Move", "confirm"):
        assert want in text, want


def test_the_ledger_help_explains_the_entry_sign():
    """The single most confusing thing on this page: a debit trade stores its
    debit as a NEGATIVE credit, so the Entry column goes negative on exactly the
    trades a reader is least sure about."""
    import page_help
    text = page_help.HELP_MD["/options/paper"]
    assert "debit" in text.lower()


def test_strikes_show_a_butterflys_two_lot_body():
    """A butterfly is the first ledger debit with a leg of qty 2; without the
    count the row read like a call spread plus a stray short call."""
    fly = {"strategy": "BUTTERFLY_CALL", "direction": "DEBIT",
           "legs": [{"kind": "call", "side": "long", "strike": 95.0, "qty": 1},
                    {"kind": "call", "side": "short", "strike": 100.0, "qty": 2},
                    {"kind": "call", "side": "long", "strike": 105.0, "qty": 1}]}
    assert paper._strikes(fly) == "L 95.00C / S 2×100.00C / L 105.00C"


def test_a_butterfly_rows_breakeven_renders_both_values():
    """The ledger writes " / " (the iron-condor convention). Rows stored before
    that fix carry ", ", and must render too rather than as an em-dash."""
    for stored in ("96.0 / 104.0", "96.0, 104.0"):
        s = paper.synth_from_trade({"symbol": "XYZ", "breakeven": stored})
        assert detail.breakeven_text(s["breakeven"]) == "$96.00 / $104.00", stored


# ── the page kit (the 2026-09-19 consistency standard) ───────────────────────
import ast  # noqa: E402


def test_ledger_status_counts_trades_and_open():
    assert paper.ledger_status([]) == ""
    assert paper.ledger_status([{"status": "OPEN"}]) == "1 trade · 1 open"
    assert paper.ledger_status([{"status": "OPEN"}, {"status": "CLOSED"},
                                {"status": "EXPIRED"}]) == "3 trades · 1 open"


def _enclosing_functions_of_requests(fn, command):
    """Names of the functions inside ``fn`` that enqueue ``command``."""
    tree = ast.parse(inspect.getsource(fn))
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            for call in ast.walk(node):
                if (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
                        and call.func.attr == "request"
                        and f"'{command}'" in ast.unparse(call)):
                    out.add(node.name)
    return out - {fn.__name__}


def test_every_delete_runs_only_after_a_confirm():
    """Delete and Delete all closed used to fire on the click."""
    for cmd in ("paper_delete", "paper_delete_closed"):
        owners = _enclosing_functions_of_requests(paper.render, cmd)
        assert owners and all(n.startswith("_confirm") for n in owners), (cmd, owners)


def test_row_actions_live_in_the_panel_footer():
    src = inspect.getsource(paper.render)
    assert "detail_panel.actions" in src
    assert "Click a trade row first" not in src
    assert "q-mt-md" not in src            # the old button row under the table


def test_the_page_is_built_from_the_kit():
    src = inspect.getsource(paper.render)
    assert 'kit.header(screen_names.name("/options/paper"), view="options:paper_trades")' in src
    assert "PAPER_CSS" not in src


# ── trade-idea rows: tag, filter, delete wording ─────────────────────────────
IDEA = {**TRADE, "trade_id": "I1", "source": "trade_idea", "idea_grade": "A",
        "entry_time": "2026-06-11T10:00:00+00:00"}


def test_paper_rows_tags_idea_rows():
    rows = {r["trade_id"]: r for r in paper.paper_rows([TRADE, IDEA])}
    assert rows["I1"]["tag"] == "Trade idea"
    assert rows["T1"]["tag"] == ""
    # Only the source field says so: a grade or label alone does not make one.
    only_grade = {**TRADE, "trade_id": "T2", "idea_grade": "A"}
    assert paper.paper_rows([only_grade])[0]["tag"] == ""


def test_an_idea_row_sits_in_the_trade_ideas_frame():
    groups = paper.frame_rows(paper.paper_rows([TRADE, IDEA]))
    assert [r["trade_id"] for r in groups["trades"]] == ["T1"]
    assert [r["trade_id"] for r in groups["ideas"]] == ["I1"]


def test_the_status_line_counts_every_row_on_the_ledger():
    closed_idea = {**IDEA, "trade_id": "I2", "status": "CLOSED"}
    assert paper.ledger_status([TRADE, IDEA, closed_idea]) == "3 trades · 2 open"


def test_delete_closed_confirm_says_trade_ideas_leave_the_list_but_are_kept():
    body = paper.DELETE_CLOSED_BODY.lower()
    assert "trade idea" in body and "leave this list" in body
    assert "kept" in body and "weekly review" in body
    assert "DELETE_CLOSED_BODY" in inspect.getsource(paper.render)


def test_cleared_idea_rows_are_off_the_ledger():
    """Delete all closed stamps a closed idea ``cleared_at`` and keeps it; the page
    lists everything else, an open idea and the user's own closed trades included."""
    cleared = {**IDEA, "trade_id": "I2", "status": "CLOSED",
               "cleared_at": "2026-10-28T10:00:00-05:00"}
    closed_idea = {**IDEA, "trade_id": "I3", "status": "CLOSED", "cleared_at": None}
    shown = [t["trade_id"] for t in paper.on_ledger([TRADE, IDEA, cleared, closed_idea])]
    assert shown == ["T1", "I1", "I3"]
    assert paper.on_ledger(None) == []
    # The page filters through it before it builds the rows, the lookup and the count.
    assert 'on_ledger(pt.get("trades"))' in inspect.getsource(paper.render)


def test_idea_row_delete_confirm_says_it_leaves_the_weekly_review():
    assert "weekly review" in paper.DELETE_IDEA_BODY
    assert paper.delete_body(IDEA) == paper.DELETE_IDEA_BODY
    assert paper.delete_body(TRADE) == paper.DELETE_BODY
    assert "weekly review" not in paper.DELETE_BODY


def test_page_help_describes_trade_ideas():
    import page_help
    text = page_help.HELP_MD["/options/paper"]
    assert "Trade idea" in text                 # the tag
    assert "5 minutes" in text                  # the exit check cadence
    assert "risk limits" in text and "do not apply" in text
    assert "Delete all closed" in text and "keeps" in text



# ── the daily SPY condor's rows ─────────────────────────────────────────────
CONDOR = {**TRADE, "trade_id": "C1", "source": "daily_condor", "strategy": "IC"}


def test_paper_rows_tag_condor_rows_with_their_own_tag_and_class():
    rows = {r["trade_id"]: r for r in paper.paper_rows([TRADE, IDEA, CONDOR])}
    assert rows["C1"]["tag"] == "SPY condor"
    assert rows["C1"]["_tag_class"] == paper.CONDOR_TAG_CLASS
    assert rows["I1"]["_tag_class"] == paper.IDEA_TAG_CLASS
    assert paper.CONDOR_TAG_CLASS != paper.IDEA_TAG_CLASS


def test_a_condor_row_is_not_an_idea_and_sits_in_the_trades_frame():
    groups = paper.frame_rows(paper.paper_rows([TRADE, IDEA, CONDOR]))
    assert sorted(r["trade_id"] for r in groups["trades"]) == ["C1", "T1"]
    assert [r["trade_id"] for r in groups["ideas"]] == ["I1"]
    assert paper.ledger_status([TRADE, IDEA, CONDOR]) == "3 trades · 3 open"


SHADOW = {**TRADE, "trade_id": "S1", "source": "idea_shadow"}


VETTED = {**TRADE, "trade_id": "V1", "source": "idea_vetted"}


def test_a_vetted_idea_wears_its_own_tag_and_sits_in_the_shadow_frame():
    rows = paper.paper_rows([TRADE, IDEA, SHADOW, VETTED])
    by_id = {r["trade_id"]: r for r in rows}
    assert by_id["V1"]["tag"] == "Vetted idea"
    assert paper.VETTED_TAG_CLASS == "bg-amber-400/15 text-amber-300 rounded-[6px]"
    assert by_id["V1"]["_tag_class"] == paper.VETTED_TAG_CLASS
    groups = paper.frame_rows(rows)
    assert [r["trade_id"] for r in groups["trades"]] == ["T1"]
    assert sorted(r["trade_id"] for r in groups["shadow"]) == ["S1", "V1"]
    assert paper.VETTED_TAG in paper.SUMMARY_ACCOUNTS


def test_a_shadow_idea_wears_its_own_tag_and_is_neither_mine_nor_an_idea():
    rows = paper.paper_rows([TRADE, IDEA, SHADOW])
    by_id = {r["trade_id"]: r for r in rows}
    assert by_id["S1"]["tag"] == "Shadow idea"
    assert by_id["S1"]["_tag_class"] == paper.SHADOW_TAG_CLASS
    assert paper.SHADOW_TAG_CLASS not in (paper.IDEA_TAG_CLASS, paper.CONDOR_TAG_CLASS)
    groups = paper.frame_rows(rows)
    assert [r["trade_id"] for r in groups["trades"]] == ["T1"]
    assert [r["trade_id"] for r in groups["ideas"]] == ["I1"]
    assert [r["trade_id"] for r in groups["shadow"]] == ["S1"]
    assert not paper.is_idea(SHADOW)


# ── the frames: trade ideas and shadow ideas each in their own ───────────────
def test_the_frames_are_trades_then_trade_ideas_then_shadow_ideas():
    assert [key for key, _ in paper.FRAMES] == ["trades", "ideas", "shadow"]
    assert [title for _, title in paper.FRAMES] == [
        "Trades", "Trade ideas", "Shadow ideas"]


def test_frame_rows_puts_each_book_in_its_own_frame():
    rows = paper.paper_rows([TRADE, IDEA, SHADOW, CONDOR])
    groups = paper.frame_rows(rows)
    assert list(groups) == ["trades", "ideas", "shadow"]
    # The condor (and the operator's own trades) stay in the Trades frame.
    assert sorted(r["trade_id"] for r in groups["trades"]) == ["C1", "T1"]
    assert [r["trade_id"] for r in groups["ideas"]] == ["I1"]
    assert [r["trade_id"] for r in groups["shadow"]] == ["S1"]
    assert paper.shown_frames(groups) == {"trades", "ideas", "shadow"}


def test_an_empty_frame_is_not_shown():
    mine = paper.frame_rows(paper.paper_rows([TRADE]))
    assert mine["ideas"] == [] and mine["shadow"] == []
    assert paper.shown_frames(mine) == {"trades"}
    ideas = paper.frame_rows(paper.paper_rows([IDEA]))
    assert paper.shown_frames(ideas) == {"ideas"}
    # Only shadow ideas on the book: the empty Trades frame is not shown.
    only_shadow = paper.frame_rows(paper.paper_rows([SHADOW]))
    assert paper.shown_frames(only_shadow) == {"shadow"}


def test_with_no_rows_at_all_the_trades_frame_alone_stays():
    assert paper.shown_frames(paper.frame_rows([])) == {"trades"}


def test_delete_closed_confirm_names_the_condor_too():
    assert "condor" in paper.DELETE_CLOSED_BODY.lower()


# ── the P/L summary under the ledger, one row per account ────────────────────
def _closed(base, tid, pnl, status="CLOSED"):
    return {**base, "trade_id": tid, "status": status, "realized_pnl": pnl}


def _open(base, tid, pnl):
    return {**base, "trade_id": tid, "status": "OPEN", "unrealized_pnl": pnl}


def test_pnl_summary_one_row_per_account_in_a_fixed_order_and_a_total():
    trades = [_open(SHADOW, "S1", 5.0), _closed(IDEA, "I1", 40.0),
              _open(TRADE, "T1", -12.5), _closed(TRADE, "T2", 100.0),
              _closed(CONDOR, "C1", -30.0, status="EXPIRED")]
    rows = paper.pnl_summary(trades)
    assert [r["account"] for r in rows] == [
        "My trades", "Trade idea", "SPY condor", "Shadow idea", "Total"]
    mine = rows[0]
    assert (mine["trades"], mine["open"], mine["closed"]) == (2, 1, 1)
    assert mine["realized"] == 100.0 and mine["unrealized"] == -12.5
    assert mine["total"] == 87.5
    # An EXPIRED trade is a closed one: its realized P/L counts.
    assert rows[2]["closed"] == 1 and rows[2]["realized"] == -30.0
    total = rows[-1]
    assert (total["trades"], total["open"], total["closed"]) == (5, 2, 3)
    assert total["realized"] == 110.0 and total["unrealized"] == -7.5
    assert total["total"] == 102.5


def test_pnl_summary_win_rate_counts_closed_trades_with_a_reading():
    trades = [_closed(TRADE, "A", 10.0), _closed(TRADE, "B", -5.0),
              _closed(TRADE, "C", 0.0), _closed(TRADE, "D", None),
              _open(TRADE, "E", 50.0)]
    row = paper.pnl_summary(trades)[0]
    # 1 win of 3 closed trades with a realized figure; the unvalued one and the
    # open one are not in the rate.
    assert row["win_rate"] == 33.33
    assert paper.pnl_summary([_open(TRADE, "E", 5.0)])[0]["win_rate"] is None


def test_pnl_summary_never_reads_a_missing_figure_as_zero():
    unpriced = _open(TRADE, "U", None)
    rows = paper.pnl_summary([unpriced])
    assert len(rows) == 1                       # one account: no Total row
    row = rows[0]
    assert row["unrealized"] is None and row["realized"] is None
    assert row["total"] is None and row["unpriced"] == 1
    # A priced trade beside it is summed; the unpriced one is still counted.
    row = paper.pnl_summary([unpriced, _open(TRADE, "P", 8.0)])[0]
    assert row["unrealized"] == 8.0 and row["unpriced"] == 1
    assert row["_unrealized_class"] == paper.pnl_class(8.0)


def test_pnl_summary_has_a_vetted_idea_row_after_the_shadow_idea():
    vetted = {**SHADOW, "source": "idea_vetted"}
    rows = paper.pnl_summary([_closed(SHADOW, "S1", 30.0), _closed(vetted, "V1", 20.0),
                              _closed(TRADE, "T1", 10.0)])
    assert [r["account"] for r in rows] == [
        "My trades", "Shadow idea", "Vetted idea", "Total"]
    assert rows[2]["realized"] == 20.0 and rows[-1]["realized"] == 60.0


def test_pnl_summary_lists_only_the_accounts_on_the_ledger():
    trades = [_closed(TRADE, "T1", 10.0), _closed(SHADOW, "S1", 30.0)]
    assert [r["account"] for r in paper.pnl_summary(trades)] == [
        "My trades", "Shadow idea", "Total"]
    assert [r["account"] for r in paper.pnl_summary([_closed(IDEA, "I1", 1.0)])] == [
        "Trade idea"]
    assert paper.pnl_summary([]) == []


def test_pnl_summary_note_names_the_unpriced_open_trades():
    assert paper.pnl_summary_note([]) == ""
    assert paper.pnl_summary_note([{"unpriced": 0}]) == ""
    one = paper.pnl_summary([_open(TRADE, "U", None), _open(IDEA, "V", 3.0)])
    assert "1 open trade" in paper.pnl_summary_note(one)
    two = paper.pnl_summary([_open(TRADE, "U", None), _open(IDEA, "V", None)])
    assert "2 open trades" in paper.pnl_summary_note(two)


def test_the_page_draws_the_summary_under_the_ledger():
    src = inspect.getsource(paper.render)
    assert "pnl_summary(trades)" in src
    # Under every frame's ledger table (2026-11-25: one table per frame).
    assert src.index("summary_table") > src.index("tables[key] = kit.table")
    assert src.index("summary_box") > src.index("for key, title in FRAMES")


def test_the_page_has_no_row_filter_switch():
    # The frames replaced the All / My trades / Trade ideas switch (2026-11-25).
    assert "ui.toggle" not in inspect.getsource(paper.render)
    assert not hasattr(paper, "FILTER_OPTIONS")


# ── live marks (cache:options:paper_live, 2026-11-24) ────────────────────────

def test_live_marks_keep_only_real_numbers():
    payload = {"marks": {"a": {"unrealized_pnl": 12.5}, "b": {"unrealized_pnl": None},
                         "c": {"unrealized_pnl": True}, "d": "junk"}}
    assert paper.live_marks(payload) == {"a": 12.5}
    assert paper.live_marks(None) == {} and paper.live_marks({"marks": []}) == {}


def test_a_live_mark_replaces_an_open_rows_pnl_only():
    rows = [TRADE, {**TRADE, "trade_id": "T2", "status": "CLOSED", "realized_pnl": 40.0}]
    out = paper.apply_live(rows, {"T1": 99.0, "T2": -5.0})
    assert out[0]["unrealized_pnl"] == 99.0
    assert "unrealized_pnl" not in out[1]               # a closed row shows its realized P/L
    assert "unrealized_pnl" not in TRADE                # the cached row is not changed
    assert paper.paper_rows(out)[0]["pnl"] == 99.0 or paper.paper_rows(out)[1]["pnl"] == 99.0


def test_no_live_marks_leaves_the_ledger_view_as_it_is():
    assert paper.apply_live([TRADE], {}) == [TRADE]


def test_the_status_line_says_when_the_pnl_is_live():
    assert paper.ledger_status([TRADE], live=True) == f"1 trade · 1 open · {paper.LIVE_NOTE}"
    assert paper.ledger_status([TRADE], live=False) == "1 trade · 1 open"
    closed = {**TRADE, "status": "CLOSED"}
    assert paper.ledger_status([closed], live=True) == "1 trade · 0 open"


def test_the_page_watches_the_live_view_and_repaints_without_rebuilding_the_panel():
    src = inspect.getsource(paper.render)
    assert "read_versions, watched" in src and "LIVE_VIEW" in src
    assert "_paint(live_only=True)" in src


def test_a_live_mark_that_changes_nothing_shown_sends_nothing(monkeypatch):
    """Audit IO-04: the live view moves every few seconds, mostly to the same
    figures, and every table went out again each time (twice). Now a table is
    sent only when its rows changed, and the poll reads off the event loop."""
    import asyncio

    from nicegui import run, ui

    async def _direct(fn, *a, **k):
        return fn(*a, **k)
    monkeypatch.setattr(run, "io_bound", _direct)
    bus_client.reset()
    b = bus_client.bus()
    b.cache_set("cache:options:paper_trades", {"trades": [TRADE]})
    b.cache_set(f"cache:{paper.LIVE_VIEW}", {"marks": {"T1": {"unrealized_pnl": 12.0}}})
    before = set(ui.context.client.elements)
    with ui.card():
        paper.render()
    made = [e for k, e in ui.context.client.elements.items() if k not in before]
    poll = next(e for e in made if isinstance(e, ui.timer) and e.interval == 2.0).callback
    sends = []
    for t in (e for e in made if isinstance(e, ui.table)):
        monkeypatch.setattr(t, "update", lambda t=t: sends.append(t.id))

    b.cache_set(f"cache:{paper.LIVE_VIEW}", {"marks": {"T1": {"unrealized_pnl": 12.0}},
                                             "ts": "later"})      # moved, same marks
    asyncio.run(poll())
    assert sends == []
    b.cache_set(f"cache:{paper.LIVE_VIEW}", {"marks": {"T1": {"unrealized_pnl": 30.0}}})
    asyncio.run(poll())
    assert sends                                   # a figure moved: it goes out
    assert len(sends) == len(set(sends))           # each table once, not twice
