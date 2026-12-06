"""Tests for the cross-page signal handoff (Send to Calculator / Paper trade)."""
import inspect

from pages.options import handoff


def test_pending_calculator_set_and_take():
    handoff.set_pending_calculator({"symbol": "MU", "type": "PCS"})
    sig = handoff.take_pending_calculator()
    assert sig == {"symbol": "MU", "type": "PCS"}
    # consumed once
    assert handoff.take_pending_calculator() is None


def test_take_pending_calculator_empty():
    handoff.take_pending_calculator()  # clear any
    assert handoff.take_pending_calculator() is None


def test_the_finder_has_no_per_row_action_column():
    """Audit UI-18/20/21: the Finder's Calculator / Paper / Expected Move moved
    into the detail panel's footer, the standard every other table follows."""
    from pages.options import finder_view, swing
    assert "actions" not in [c["name"] for c in finder_view.finder_columns()]
    assert not hasattr(handoff, "_STRATEGY_ACTIONS_SLOT")
    assert "with detail_panel.actions:" in inspect.getsource(swing.render)


def test_only_the_paper_action_is_gated():
    """Calculator + Expected Move stay available on a stale row — reviewing a
    dropped signal is the point of the day union; only BOOKING it is the hazard.
    The Paper button hides, and its send checks again, on the row's own
    ``_allow_paper``."""
    from pages.options import swing
    src = inspect.getsource(swing.render)
    assert src.count("_selected_allows_paper()") == 3


def test_handoff_is_engine_free():
    """Regression: the last options-engine import is gone. The module must not
    import ``paper_trader`` or do any ``OPTIONS_SCANNER``/``sys.path`` glue —
    paper-trade creation goes through the bus instead."""
    src = inspect.getsource(handoff)
    assert "paper_trader" not in src
    assert "OPTIONS_SCANNER" not in src
    assert "import sys" not in src
    assert "sys.path" not in src
    # It now drives paper-trade creation through the bus command.
    assert "import bus_client" in src
    assert "paper_create" in src
