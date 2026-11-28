"""shared/console_read.py: the market console's decisions, held once.

The 30-minute phone image (services/options_svc/market_console.py) and the
Tier-1 console pages used to carry about eighteen copies of these functions,
with only the regime words pinned. The tests here pin the decisions that had
drifted between the copies (measured 2026-11-28), and that both renderers now
take them from this module rather than growing a copy back.
"""
import ast
import math
import pathlib

import pytest

from shared import console_read as cr

ROOT = pathlib.Path(__file__).resolve().parents[2]
NAN, INF = float("nan"), float("inf")


# --- the drifts that were measured -----------------------------------------

@pytest.mark.parametrize("v", [None, NAN, INF, -INF, "abc", True, [], {}])
def test_no_composite_reading_is_flat_never_the_caution_tone(v):
    """The page's copy fell through a 5.0 default to "warn": a missing total
    read as a middling one."""
    assert cr.band_tone(v) == "flat"


@pytest.mark.parametrize("v, tone", [(6.5, "pos"), (9, "pos"), (4.5, "neg"),
                                     (0.0, "neg"), (5.0, "warn"), ("7", "pos")])
def test_band_tone_bands(v, tone):
    assert cr.band_tone(v) == tone


@pytest.mark.parametrize("v, tone", [
    ("+0.30", "pos"), ("−0.30", "neg"), ("-0.30", "neg"), ("0.00", "flat"),
    (0.3, "pos"), (-0.3, "neg"), (None, "flat"), ("inf", "flat"),
    (INF, "flat"), (NAN, "flat"), ("abc", "flat")])
def test_change_tone(v, tone):
    assert cr.change_tone(v) == tone


@pytest.mark.parametrize("v", [True, False, None, NAN, INF, -INF, "x"])
def test_a_membership_that_is_not_a_number_is_zero(v):
    """A bool True counted as a full 100% membership in one copy."""
    assert cr.frac(v) == 0.0


def test_membership_is_clamped():
    assert cr.frac(1.4) == 1.0 and cr.frac(-0.2) == 0.0 and cr.frac("0.25") == 0.25


def test_change_prints_two_decimals():
    """The image printed one decimal, the page two."""
    assert cr.change_pp({"change": 0.02}) == ("+2.00pp", "pos")
    assert cr.change_pp({"change": -0.084}) == ("−8.40pp", "neg")
    assert cr.change_pp({"change": 0.0}) == ("+0.00pp", "pos")
    assert cr.change_pp({"change": 0.1, "flat": True}) == (cr.DASH, None)
    assert cr.change_pp(None) == (cr.DASH, None)


def _pts():
    return [{"ts": 1, "memberships": {"trending": 0.4, "crisis": 0.3,
                                      "breakout": 0.0}},
            {"ts": 2, "memberships": {"trending": 0.5, "crisis": 0.3,
                                      "breakout": 0.0}}]


def test_footer_prints_two_decimals():
    line = cr.footer_summary(_pts())
    assert "Trending leads Stressed by 20.00 pp" in line
    assert "tightest spread today 10.00 pp" in line
    assert "balanced, breakout, whipsaw dormant" in line
    assert cr.footer_summary([]) == "Waiting for the regime classifier"
    assert cr.footer_summary(None) == "Waiting for the regime classifier"


# --- the shapes both renderers build on -------------------------------------

def test_callouts_use_the_rows_a_renderer_passes():
    """The page's rows carry a colour; the callouts must hand those back."""
    rows = [dict(r, color="#abc") for r in cr.rank_rows(_pts())]
    c = cr.callouts(_pts(), rows=rows)
    assert c["dominant"] is rows[0] and c["dominant"]["color"] == "#abc"
    assert cr.callouts(_pts())["dominant"]["key"] == "trending"
    assert cr.callouts([]) == {"dominant": None, "biggest_move": None,
                               "emerging": None}


def test_session_points_keep_only_the_current_session():
    pts = [{"ts": 0, "memberships": {}},
           {"ts": cr.SESSION_GAP_SEC + 1, "memberships": {}},
           {"ts": cr.SESSION_GAP_SEC + 2, "memberships": {}}]
    assert cr.session_points(pts) == pts[1:]


def test_rank_rows_ties_break_on_the_fixed_order():
    rows = cr.rank_rows([{"ts": 1, "memberships": {}}])
    assert [r["key"] for r in rows] == list(cr.REGIME_ORDER)


@pytest.mark.parametrize("v, band", [(70, "positive"), (65, "yellow"), (55, "olive"),
                                     (35, "warning"), (34.99, "negative"),
                                     (None, "muted"), (NAN, "muted"),
                                     (True, "muted")])
def test_score_band(v, band):
    assert cr.score_band(v) == band


def test_hero_and_dial_have_no_reading_for_junk():
    assert cr.hero_text(NAN)[0] == cr.DASH
    assert cr.dial_confidence(NAN) is None
    assert cr.dial_confidence(1.5) == 1.0
    assert cr.bipolar(NAN)["value"] is None


def test_delta_has_no_arrow_without_both_readings():
    assert cr.delta(NAN, 50, "WEEK") is None
    assert cr.delta(55, None, "WEEK") is None


def test_divergence_needs_both_scores():
    d = {"high": {"name": "Breadth", "score": 10}, "low": {"name": "Rotation", "score": 5}}
    assert cr.divergence_text(d) == "Breadth 10 vs Rotation 5"
    assert cr.divergence_bars({"high": d["high"], "low": {"name": "x", "score": NAN}}) == []
    assert not math.isnan(cr.divergence_bars(d)[0][1])


# --- no copy grows back -----------------------------------------------------

DELEGATES = [
    "services/options_svc/market_console.py",
    "webgui/pages/console.py",
    "webgui/pages/console_cards.py",
    "webgui/pages/console_dial.py",
    "webgui/pages/console_regime.py",
    "webgui/pages/console_page.py",
    "webgui/pages/regime_mix.py",
    "webgui/pages/sentiment.py",
]
# Names that were copies and must stay bindings to console_read, never a def.
NO_LOCAL_DEF = {"score_band", "segmented_cells", "split_tag", "_looks_numeric",
                "_hex_rgb", "_mix", "_safe", "divergence_bars", "divergence_text",
                "word_tone", "_word_tone", "band_tone", "_band_tone", "change_tone",
                "_change_tone", "_dial_conf", "_safe_confidence", "_memberships",
                "session_points", "regime_note", "lead_margin", "footer_summary",
                "_frac"}


def _delegates(fn):
    """A def kept only for its docstring: its one statement is
    ``return _cr.<name>(...)``."""
    body = [s for s in fn.body
            if not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant))]
    if len(body) != 1 or not isinstance(body[0], ast.Return):
        return False
    call = body[0].value
    return (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
            and getattr(call.func.value, "id", None) == "_cr")


@pytest.mark.parametrize("rel", DELEGATES)
def test_each_renderer_takes_the_shared_module(rel):
    tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
    imports = any(isinstance(n, ast.ImportFrom) and n.module == "shared"
                  and any(a.name == "console_read" for a in n.names)
                  for n in tree.body)
    assert imports, f"{rel} no longer imports shared.console_read"
    defs = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)
            and not _delegates(n)}
    assert not (defs & NO_LOCAL_DEF), (
        f"{rel} grew a local copy of {sorted(defs & NO_LOCAL_DEF)}; "
        "change shared/console_read.py instead")
