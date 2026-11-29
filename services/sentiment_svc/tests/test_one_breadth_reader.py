"""The service reads A/D and coerces readings with live_composite's own helpers.

Until 2026-11-28 compute.py held a byte-identical ``_safe_float`` and an inline
``_first`` breadth reader beside live_composite's; the two could drift on which
quote field or which symbol wins.
"""
import ast
import pathlib

from services.sentiment_svc import compute as C

ROOT = pathlib.Path(__file__).resolve().parents[3]


def test_compute_binds_live_composites_helpers():
    import live_composite
    assert C._safe_float is live_composite._safe_float
    assert C.first_reading is live_composite.first_reading


def test_first_reading_takes_the_first_usable_symbol():
    import live_composite as lc
    assert lc.first_reading({"$ADVN": {"last": 1800}}, "advn") == 1800.0
    assert lc.first_reading({"$ADVN": {"mark": 7}}, "advn") == 7.0
    assert lc.first_reading({}, "decn") is None
    assert lc.first_reading({"$DECN": "junk"}, "decn") is None


def test_no_private_copy_grows_back():
    for rel in ("services/sentiment_svc/compute.py", "sentiment-dashboard/live_composite.py"):
        tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
        names = [n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]
        assert "_first" not in names, rel
    tree = ast.parse((ROOT / "services/sentiment_svc/compute.py").read_text(encoding="utf-8"))
    assert "_safe_float" not in {n.name for n in ast.walk(tree)
                                 if isinstance(n, ast.FunctionDef)}
