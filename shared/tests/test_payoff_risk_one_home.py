"""Payoff and risk facts held once (2026-11-28).

* ``shared.structures.profit_unbounded`` / ``loss_unbounded``: strategy_table,
  finder_view and tools/measure_finder_public each held the rule.
* ``shared.structures.credit_spread_max_loss``: rescue's candidates and
  paper_adjust's applied rescue (200,000 inputs, same rounded figure).
* ``services/options_svc/options_pricing.calculator``: the scalp simulator's
  and the site ideas' identical loaders.
"""
import pathlib
import sys

import pytest

from shared import structures

ROOT = pathlib.Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("sig, profit, loss", [
    ({"unbounded_profit": True}, True, False),
    ({"unbounded_loss": True}, False, True),
    ({"unbounded": True, "max_profit": None}, True, False),     # legacy long
    ({"unbounded": True, "max_profit": 250.0}, False, True),    # legacy naked short
    ({"unbounded": False, "max_profit": None}, False, False),   # unknown reward
    ({}, False, False),
    (None, False, False),
])
def test_which_side_is_unbounded(sig, profit, loss):
    assert structures.profit_unbounded(sig) is profit
    assert structures.loss_unbounded(sig) is loss


def test_credit_spread_max_loss():
    # Audit AC-13: a 10-wide spread whose remaining position carries 2.40.
    assert structures.credit_spread_max_loss(10, 1, 240.0) == 760.0
    assert structures.credit_spread_max_loss(5, 3, 2000.0) == 0.0      # never negative
    assert structures.credit_spread_max_loss(2.5, 2, 101.0) == 399.0


def test_rescue_and_the_applied_rescue_reserve_one_figure():
    from services.options_svc import rescue
    sys.path.insert(0, str(ROOT / "options-scanner"))
    import paper_adjust
    for w, q, c in [(10, 1, 2.40), (5, 3, 1.15), (2.5, 7, 0.37), (1, 1, 1.3)]:
        assert paper_adjust._standalone_max_loss(w, q, c) == \
            rescue._spread_max_loss_dollars(w, q, c * 100 * q)
    assert paper_adjust._standalone_max_loss(0, 1, 1.0) is None      # its own guard
    assert paper_adjust._standalone_max_loss(5, 1, float("nan")) is None


def test_one_pricing_loader():
    from services.options_svc import options_pricing, scalp_sim, site_ideas
    assert scalp_sim._calc is options_pricing.calculator
    assert site_ideas._calc is options_pricing.calculator
    assert hasattr(options_pricing.calculator(), "bs_price")


@pytest.mark.parametrize("rel, banned", [
    ("webgui/pages/options/finder_view.py", 'sig.get("unbounded_loss")'),
    ("webgui/pages/options/strategy_table.py", 'signal.get("unbounded_loss")'),
    ("tools/measure_finder_public.py", 'sig.get("unbounded_loss")'),
    ("options-scanner/paper_adjust.py", "(width - credit) * MULTIPLIER"),
    ("services/options_svc/rescue.py", "width * 100 * qty - total_credit_dollars"),
    ("services/options_svc/scalp_sim.py", "import options_calculator"),
    ("services/options_svc/site_ideas.py", "import options_calculator"),
])
def test_no_copy_grows_back(rel, banned):
    assert banned not in (ROOT / rel).read_text(encoding="utf-8"), rel
