"""shared.quotes: the ONE mid price, and the callers bound to it.

Measured 2026-11-28 over one quote battery: several callers took a crossed
quote as a price, three passed a NaN or an infinity through, one read 0 x 0 as
a mid of 0.00 and two read a bid with no offer as half the bid.
"""
import ast
import math
import pathlib

import pytest

from shared.quotes import below_floor, contract_mid, floor_value, mark_or_mid, mid

REPO = pathlib.Path(__file__).resolve().parents[2]
NAN, INF = float("nan"), float("inf")


class TestMid:
    def test_a_normal_quote(self):
        assert mid(1.00, 1.10) == pytest.approx(1.05)

    def test_a_locked_quote_is_a_market(self):
        assert mid(1.00, 1.00) == 1.00

    def test_returns_a_float(self):
        assert isinstance(mid(1, 2), float)

    @pytest.mark.parametrize("bid,ask", [
        (1.20, 1.00),          # crossed
        (1.00, 0.0),           # bid with no offer
        (0.0, 0.0),            # no market at all
        (-0.05, 1.10),         # negative bid
        (None, 1.10), (1.00, None), (None, None),
        (NAN, 1.10), (1.00, NAN), (1.00, INF), (INF, INF),
        (True, 1.10), (1.00, True),
        ("1.00", "1.10"),      # text is not a quote here
    ])
    def test_never_a_market(self, bid, ask):
        assert mid(bid, ask, zero_bid_max_ask=math.inf) is None

    def test_zero_bid_refused_by_default(self):
        assert mid(0.0, 0.05) is None

    def test_zero_bid_under_the_limit_is_a_market(self):
        assert mid(0.0, 0.05, zero_bid_max_ask=0.05) == pytest.approx(0.025)
        assert mid(0.0, 0.06, zero_bid_max_ask=0.05) is None

    def test_zero_bid_with_infinite_limit_takes_any_offer(self):
        assert mid(0.0, 1.20, zero_bid_max_ask=math.inf) == pytest.approx(0.60)


class TestContract:
    def test_contract_mid(self):
        assert contract_mid({"bid": 1.0, "ask": 1.1}) == pytest.approx(1.05)

    @pytest.mark.parametrize("c", [None, [], "x", {}])
    def test_not_a_contract(self, c):
        assert contract_mid(c) is None
        assert mark_or_mid(c) is None

    def test_mark_is_preferred(self):
        assert mark_or_mid({"bid": 1.0, "ask": 1.1, "mark": 1.07}) == 1.07

    @pytest.mark.parametrize("bad", [0, -1.0, NAN, INF, True, None])
    def test_an_unusable_mark_falls_back_to_the_mid(self, bad):
        assert mark_or_mid({"bid": 1.0, "ask": 1.1, "mark": bad}) == pytest.approx(1.05)

    def test_an_unusable_mark_and_a_crossed_quote_is_nothing(self):
        assert mark_or_mid({"bid": 1.2, "ask": 1.0, "mark": NAN}) is None

    def test_the_mark_survives_a_crossed_quote(self):
        assert mark_or_mid({"bid": 1.2, "ask": 1.0, "mark": 1.07}) == 1.07


# Every caller moved on 2026-11-28 reaches the one module. A new private
# (bid + ask) / 2 is how the five ideas of a market came about.
BOUND = {
    "services/options_svc/compute.py",
    "services/options_svc/flow_alerts.py",
    "services/options_svc/scalp_call.py",
    "services/options_svc/tools_public.py",
    "shared/live_order.py",
    "webgui/pages/options/chain_grid.py",
    "options-scanner/signal_repricer.py",
    "options-scanner/strategy_scanner.py",
    "options-scanner/scanner_engine.py",
    "options-scanner/trade_analyzer.py",
    "schwab-proxy/trade_detector.py",
}


@pytest.mark.parametrize("rel", sorted(BOUND))
def test_caller_imports_shared_quotes(rel):
    tree = ast.parse((REPO / rel).read_text(encoding="utf-8"))
    found = any(
        isinstance(n, ast.ImportFrom) and (
            n.module == "shared.quotes"
            or (n.module == "shared" and any(a.name == "quotes" for a in n.names)))
        for n in ast.walk(tree))
    assert found, f"{rel} no longer imports shared.quotes"


# ── the no-arbitrage floor ─────────────────────────────────────────────────
# Prod, 2026-12-09: SOFI's Dec 11 12 call was priced near 1.12-1.19 while SOFI
# stood at 13.23-13.41 (intrinsic 1.23-1.41) and the contract was TRADING at
# 1.27-1.40. A call condor built on it posted at a 0.142 debit against a fair
# ~0.33, and its Ledger mark went to -0.01 and stopped it out 11 minutes later.
R = 0.045
T2 = 2.3 / 365          # Wednesday 08:40 CT to Friday's close, about


class TestFloor:
    def test_a_call_floor_is_spot_less_the_discounted_strike(self):
        assert floor_value("call", 13.23, 12.0, T2, rate=R) == pytest.approx(
            13.23 - 12.0 * math.exp(-R * T2))

    def test_a_put_floor_is_the_discounted_strike_less_spot(self):
        assert floor_value("put", 6800.0, 7000.0, 0.25, rate=R) == pytest.approx(
            7000.0 * math.exp(-R * 0.25) - 6800.0)

    def test_a_dividend_yield_lowers_a_call_floor(self):
        plain = floor_value("call", 700.0, 600.0, 0.25, rate=R)
        paid = floor_value("call", 700.0, 600.0, 0.25, rate=R, div_yield=0.012)
        assert paid == pytest.approx(700.0 * math.exp(-0.012 * 0.25)
                                     - 600.0 * math.exp(-R * 0.25))
        assert paid < plain

    def test_an_out_of_the_money_option_has_a_floor_of_zero(self):
        assert floor_value("call", 13.23, 14.0, T2, rate=R) == 0.0
        assert floor_value("put", 13.23, 12.0, T2, rate=R) == 0.0

    @pytest.mark.parametrize("kind,spot,strike,years", [
        ("stock", 13.0, 12.0, T2), ("call", None, 12.0, T2), ("call", 0.0, 12.0, T2),
        ("call", NAN, 12.0, T2), ("call", 13.0, None, T2), ("call", 13.0, 12.0, None),
        ("call", 13.0, 12.0, -1.0), ("call", True, 12.0, T2),
    ])
    def test_unusable_inputs_have_no_floor(self, kind, spot, strike, years):
        assert floor_value(kind, spot, strike, years, rate=R) is None


class TestBelowFloor:
    def test_the_sofi_entry_quote_is_below_its_floor(self):
        assert below_floor(1.12, "call", 13.23, 12.0, T2, rate=R, tolerance=0.05,
                           tolerance_pct=2.0)

    def test_the_sofi_stop_quote_is_below_its_floor(self):
        assert below_floor(1.19, "call", 13.41, 12.0, T2, rate=R, tolerance=0.05,
                           tolerance_pct=2.0)

    def test_the_price_it_actually_traded_at_is_not(self):
        assert not below_floor(1.27, "call", 13.23, 12.0, T2, rate=R,
                               tolerance=0.05, tolerance_pct=2.0)

    def test_a_european_put_under_intrinsic_but_over_its_discounted_floor_is_kept(self):
        # $SPX: 45 days of discounting is ~$39 on a 7000 strike, so a deep put
        # rightly trades well under its 200 of intrinsic value.
        years = 45 / 365
        fair = 7000.0 * math.exp(-R * years) - 6800.0
        assert fair < 200.0
        assert not below_floor(fair + 0.5, "put", 6800.0, 7000.0, years, rate=R,
                               tolerance=0.05, tolerance_pct=2.0)

    def test_the_tolerance_is_the_larger_of_dollars_and_percent_of_the_floor(self):
        floor = floor_value("put", 6800.0, 7000.0, 0.0, rate=R)       # 200.00
        # 2% of 200 is 4.00, more than the 0.05 in dollars.
        assert not below_floor(floor - 3.9, "put", 6800.0, 7000.0, 0.0, rate=R,
                               tolerance=0.05, tolerance_pct=2.0)
        assert below_floor(floor - 4.1, "put", 6800.0, 7000.0, 0.0, rate=R,
                           tolerance=0.05, tolerance_pct=2.0)
        # A small floor: the dollars win.
        assert not below_floor(0.96, "call", 11.0, 10.0, 0.0, rate=R,
                               tolerance=0.05, tolerance_pct=2.0)
        assert below_floor(0.94, "call", 11.0, 10.0, 0.0, rate=R,
                           tolerance=0.05, tolerance_pct=2.0)

    def test_an_out_of_the_money_option_is_never_below(self):
        assert not below_floor(0.0, "call", 13.23, 14.0, T2, rate=R)

    @pytest.mark.parametrize("price", [None, NAN, "1.00", True])
    def test_no_price_is_never_below(self, price):
        assert not below_floor(price, "call", 13.23, 12.0, T2, rate=R)

    def test_no_spot_skips_the_check(self):
        assert not below_floor(0.10, "call", None, 12.0, T2, rate=R)
