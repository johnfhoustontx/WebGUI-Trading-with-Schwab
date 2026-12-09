"""shared.paper_limits: the paper books' per-trade caps from config/paper.toml."""
import math

import pytest

from shared import paper_limits as pl


@pytest.fixture
def toml(tmp_path, monkeypatch):
    """Point the loader at a scratch file; returns a writer."""
    path = tmp_path / "paper.toml"
    from shared.config_toml import toml_loader

    load, reset = toml_loader(path, pl.DEFAULTS, label="paper.toml")
    monkeypatch.setattr(pl, "load", load)

    def write(text):
        path.write_text(text, encoding="utf-8")
        reset()
    return write


def test_shipped_values():
    # The Account's three caps were raised on 2026-11-21. On 2026-11-23 the
    # Ledger's per-trade cap was taken off (0) and its symbol cap raised.
    assert pl.max_risk_per_trade() == 1500.0
    assert pl.max_risk_per_symbol() == 1500.0
    assert pl.max_risk_per_sector() == 3000.0
    assert pl.ledger_max_risk_per_trade() == 0.0
    assert pl.ledger_max_risk_per_symbol() == 1500.0
    assert pl.ledger_max_risk_per_sector() == 1500.0


def test_a_symbol_cap_never_sits_below_its_books_trade_cap():
    """``book_caps`` sums the new trade into its symbol, so a symbol cap under the
    per-trade cap silently refuses every trade between the two."""
    assert pl.max_risk_per_symbol() >= pl.max_risk_per_trade()
    assert pl.ledger_max_risk_per_symbol() >= pl.ledger_max_risk_per_trade()


def test_zero_switches_the_ledger_per_trade_cap_off(toml):
    # The one cap where 0 is a setting: book_caps skips the rung ("no per-trade
    # limit"). Every other cap still treats 0 as unusable (below).
    toml("[risk]\nledger_max_risk_per_trade = 750\n")
    assert pl.ledger_max_risk_per_trade() == 750.0
    toml("[risk]\nledger_max_risk_per_trade = 0\n")
    assert pl.ledger_max_risk_per_trade() == 0.0


@pytest.mark.parametrize("bad", ["-5", "nan", "inf", "true", '"x"'])
def test_an_unusable_ledger_per_trade_cap_reads_as_no_limit(toml, bad):
    toml(f"[risk]\nledger_max_risk_per_trade = {bad}\n")
    assert pl.ledger_max_risk_per_trade() == pl.DEFAULTS["risk"]["ledger_max_risk_per_trade"]


def test_the_file_overrides_each_cap(toml):
    toml("[risk]\nmax_risk_per_trade = 300\nledger_max_risk_per_trade = 900.5\n"
         "max_risk_per_symbol = 410\nmax_risk_per_sector = 820\n"
         "ledger_max_risk_per_symbol = 430\nledger_max_risk_per_sector = 860\n")
    assert pl.max_risk_per_trade() == 300.0
    assert pl.ledger_max_risk_per_trade() == 900.5
    assert pl.max_risk_per_symbol() == 410.0
    assert pl.max_risk_per_sector() == 820.0
    assert pl.ledger_max_risk_per_symbol() == 430.0
    assert pl.ledger_max_risk_per_sector() == 860.0


@pytest.mark.parametrize("key", ["max_risk_per_trade", "max_risk_per_symbol",
                                 "max_risk_per_sector", "ledger_max_risk_per_symbol",
                                 "ledger_max_risk_per_sector"])
@pytest.mark.parametrize("bad", ["0", "-5", "nan", "inf", "true", '"x"'])
def test_an_unusable_cap_falls_back_to_the_default(toml, key, bad):
    # A zero cap refuses every trade; a NaN makes every ">" False and switches
    # the cap off. Neither may bind.
    toml(f"[risk]\n{key} = {bad}\n")
    assert getattr(pl, key)() == pl.DEFAULTS["risk"][key]


def test_a_missing_file_is_the_defaults(toml):
    toml("")
    assert pl.ledger_max_risk_per_trade() == 0.0
    assert math.isclose(pl.ledger_max_risk_per_symbol(), 1500.0)


def test_the_shipped_file_matches_the_defaults():
    import tomllib

    from repo_paths import PAPER_TOML

    with open(PAPER_TOML, "rb") as fh:
        shipped = tomllib.load(fh)
    assert shipped == pl.DEFAULTS


# --- trade ideas in the Paper Ledger ([idea_trades]) -------------------------

_IDEA_DEFAULTS = {"enabled": True, "sizing": "live", "quantity": 1, "mark_interval_min": 5,
                  "debit_stop_frac": 0.60, "clean_mae_pct": 25.0, "min_n": 5,
                  "review_model": "sonnet"}


def test_idea_trades_defaults():
    assert pl.idea_trades() == _IDEA_DEFAULTS


def test_idea_trades_has_no_review_length_setting(toml):
    """The weekly review runs on the Claude Code CLI, which takes no output cap,
    so a length setting would do nothing: there is none, and a stale one in an
    operator's file is ignored."""
    assert "review_max_tokens" not in pl.DEFAULTS["idea_trades"]
    toml("[idea_trades]\nreview_max_tokens = 6000\n")
    assert pl.idea_trades() == _IDEA_DEFAULTS


def test_idea_trades_file_overrides_each_key(toml):
    toml("[idea_trades]\nenabled = false\nsizing = \"fixed\"\nquantity = 2\n"
         "mark_interval_min = 15\n"
         "debit_stop_frac = 0.5\nclean_mae_pct = 40\nmin_n = 8\n"
         'review_model = "haiku"\n')
    assert pl.idea_trades() == {"enabled": False, "sizing": "fixed", "quantity": 2,
                                "mark_interval_min": 15, "debit_stop_frac": 0.5,
                                "clean_mae_pct": 40.0, "min_n": 8,
                                "review_model": "haiku"}


@pytest.mark.parametrize("key,bad", [
    ("quantity", 0), ("quantity", True), ("quantity", 1.5),
    ("mark_interval_min", -5), ("mark_interval_min", 0), ("mark_interval_min", 61),
    ("debit_stop_frac", 1.5), ("debit_stop_frac", 0), ("debit_stop_frac", float("nan")),
    ("debit_stop_frac", float("inf")),
    ("clean_mae_pct", 0), ("clean_mae_pct", 101), ("clean_mae_pct", float("nan")),
    ("min_n", "x"), ("min_n", 0), ("min_n", False),
    ("enabled", "yes"), ("enabled", 1),
    ("sizing", "half"), ("sizing", ""), ("sizing", 1), ("sizing", True),
    ("review_model", ""), ("review_model", "  "), ("review_model", 5),
])
def test_idea_trades_bad_value_falls_back(monkeypatch, key, bad):
    monkeypatch.setattr(pl, "load", lambda: {"idea_trades": {key: bad}})
    assert pl.idea_trades()[key] == pl.DEFAULTS["idea_trades"][key]


def test_idea_trades_keeps_the_good_keys_beside_a_bad_one(monkeypatch):
    monkeypatch.setattr(pl, "load", lambda: {"idea_trades": {"quantity": 0, "min_n": 9}})
    got = pl.idea_trades()
    assert got["quantity"] == 1 and got["min_n"] == 9


def test_idea_trades_boundaries_are_accepted(monkeypatch):
    monkeypatch.setattr(pl, "load", lambda: {"idea_trades": {
        "mark_interval_min": 60, "debit_stop_frac": 1, "clean_mae_pct": 100}})
    got = pl.idea_trades()
    assert (got["mark_interval_min"], got["debit_stop_frac"], got["clean_mae_pct"]) == (60, 1.0, 100.0)


def test_idea_trades_survives_a_table_that_is_not_a_table(monkeypatch):
    monkeypatch.setattr(pl, "load", lambda: {"idea_trades": "oops"})
    assert pl.idea_trades() == _IDEA_DEFAULTS


def test_sizing_reads_any_case(monkeypatch):
    monkeypatch.setattr(pl, "load", lambda: {"idea_trades": {"sizing": " Fixed "}})
    assert pl.idea_trades()["sizing"] == "fixed"


# --- booking_quantity: the Ledger books the live ticket's opening size --------

def _live(monkeypatch, risk=1000.0, ceiling=50):
    from shared import live_orders_config as loc
    monkeypatch.setattr(loc, "default_risk_usd", lambda: risk)
    monkeypatch.setattr(loc, "max_contracts", lambda: ceiling)


@pytest.mark.parametrize("risk_one, want", [
    (250.0, 4),        # 4 x $250 = $1,000, the budget exactly
    (300.0, 3),        # a 4th would be $1,200
    (1000.0, 1),
    (1500.0, 1),       # one contract over the budget still books 1, as the ticket
    (None, 1),         # an unbounded loss
    (float("nan"), 1),
    (0.0, 1),
])
def test_live_sizing_is_the_live_tickets_opening_size(monkeypatch, risk_one, want):
    from shared import live_order
    _live(monkeypatch)
    cfg = {"sizing": "live", "quantity": 7}
    assert pl.booking_quantity(cfg, risk_one) == want
    # the ticket's own rule, called the way live_order_handlers calls it
    assert want == live_order.default_contracts(risk_one, 1000.0, 50)


def test_live_sizing_follows_the_live_order_settings(monkeypatch):
    _live(monkeypatch, risk=2000.0, ceiling=5)
    assert pl.booking_quantity({"sizing": "live", "quantity": 1}, 250.0) == 5
    _live(monkeypatch, risk=2000.0, ceiling=50)
    assert pl.booking_quantity({"sizing": "live", "quantity": 1}, 250.0) == 8


def test_fixed_sizing_books_the_quantity(monkeypatch):
    _live(monkeypatch)
    assert pl.booking_quantity({"sizing": "fixed", "quantity": 3}, 100.0) == 3


def test_the_shipped_file_sizes_both_bookers_live():
    assert pl.idea_trades()["sizing"] == "live"
    assert pl.daily_condor()["sizing"] == "live"


def test_the_idea_review_slot_ships_at_1530():
    from datetime import time

    from shared import market_calendar as mc
    assert mc.slot_times("idea_review")["at"] == time(15, 30)
    assert mc._DEFAULTS["slots"]["idea_review"] == {"at": "15:30"}


# --- the zero-bid mark bound (audit AC-08) -----------------------------------

def test_the_zero_bid_bound_ships_at_a_quarter():
    from shared import paper_limits
    assert paper_limits.zero_bid_max_ask() == 0.25


def test_an_unusable_zero_bid_bound_reads_as_the_default(monkeypatch):
    import pytest
    from shared import paper_limits
    for bad in (-1, float("nan"), "0.1", True, None):
        monkeypatch.setattr(paper_limits, "load", lambda b=bad: {"marks": {"zero_bid_max_ask": b}})
        assert paper_limits.zero_bid_max_ask() == 0.25, bad
    monkeypatch.setattr(paper_limits, "load", lambda: {"marks": {"zero_bid_max_ask": 0}})
    assert paper_limits.zero_bid_max_ask() == 0.0
    monkeypatch.setattr(paper_limits, "load", lambda: {"marks": "oops"})
    assert paper_limits.zero_bid_max_ask() == pytest.approx(0.25)


# ── [live_marks] (the Paper Ledger marked from the option stream) ─────────────

def test_live_marks_defaults_match_the_shipped_file():
    import tomllib

    from repo_paths import PAPER_TOML
    shipped = tomllib.loads(PAPER_TOML.read_text(encoding="utf-8"))["live_marks"]
    assert shipped == pl.DEFAULTS["live_marks"]


@pytest.mark.parametrize("key,bad", [
    ("enabled", "yes"), ("exits", 1), ("interval_sec", 0), ("interval_sec", 61),
    ("interval_sec", 2.5), ("confirm_sec", -1), ("confirm_sec", 301),
    ("peak_write_sec", 4), ("peak_write_sec", True)])
def test_live_marks_bad_value_falls_back(monkeypatch, key, bad):
    monkeypatch.setattr(pl, "load", lambda: {"live_marks": {key: bad}})
    assert pl.live_marks()[key] == pl.DEFAULTS["live_marks"][key]


def test_live_marks_keeps_the_good_keys_beside_a_bad_one(monkeypatch):
    monkeypatch.setattr(pl, "load", lambda: {"live_marks": {
        "exits": False, "confirm_sec": 0, "interval_sec": "fast"}})
    got = pl.live_marks()
    assert got["exits"] is False and got["confirm_sec"] == 0
    assert got["interval_sec"] == pl.DEFAULTS["live_marks"]["interval_sec"]


def test_live_marks_with_no_section_is_the_defaults(monkeypatch):
    monkeypatch.setattr(pl, "load", lambda: {})
    assert pl.live_marks() == pl.DEFAULTS["live_marks"]


# --- the no-arbitrage floor on a mark (SOFI condor, 2026-12-09) --------------

def test_the_mark_floor_tolerance_ships_at_five_cents_or_two_percent():
    from shared import paper_limits
    assert paper_limits.mark_floor_tolerance() == (0.05, 2.0)


def test_the_shipped_marks_table_matches_the_defaults():
    import tomllib

    from repo_paths import PAPER_TOML
    shipped = tomllib.loads(PAPER_TOML.read_text(encoding="utf-8"))["marks"]
    assert shipped == pl.DEFAULTS["marks"]


def test_an_unusable_mark_floor_tolerance_reads_as_the_default(monkeypatch):
    from shared import paper_limits
    for bad in (-1, float("nan"), float("inf"), "0.1", True, None):
        monkeypatch.setattr(paper_limits, "load", lambda b=bad: {
            "marks": {"floor_tolerance": b, "floor_tolerance_pct": b}})
        assert paper_limits.mark_floor_tolerance() == (0.05, 2.0), bad
    monkeypatch.setattr(paper_limits, "load", lambda: {
        "marks": {"floor_tolerance": 0, "floor_tolerance_pct": 10}})
    assert paper_limits.mark_floor_tolerance() == (0.0, 10.0)
    monkeypatch.setattr(paper_limits, "load", lambda: {"marks": "oops"})
    assert paper_limits.mark_floor_tolerance() == (0.05, 2.0)
