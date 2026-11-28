"""One standard normal CDF: options_calculator.norm_cdf.

Until 2026-11-28 strategy_scanner._norm_cdf and compute._covered_pop each wrote
``0.5 * (1 + erf(x / sqrt(2)))`` beside the calculator's ``0.5 * erfc(-x /
sqrt(2))``. The answers matched to 1e-15 inside +-6 sigma, but the erf form
cancels to exactly 0 in an upper tail the erfc form still resolves. This test
reads source text (it imports nothing) and fails on a new copy.
"""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]
HOME = ROOT / "options-scanner" / "options_calculator.py"
SKIP = {".venv", "venv", "node_modules", ".git", "tests", "__pycache__"}
COPY = re.compile(r"math\.erfc?\(|^\s*def\s+_?norm_?cdf\s*\(", re.M)


def _sources():
    for p in ROOT.rglob("*.py"):
        if SKIP & set(p.relative_to(ROOT).parts) or p.name.startswith("test_"):
            continue
        yield p


def test_no_second_normal_cdf():
    hits = [f"{p.relative_to(ROOT)}:{src.count(chr(10), 0, m.start()) + 1}"
            for p in _sources() if p != HOME
            for src in [p.read_text(encoding="utf-8", errors="replace")]
            for m in COPY.finditer(src)]
    assert not hits, ("a second normal CDF; use options_calculator.norm_cdf: "
                      + ", ".join(hits))


def test_the_home_still_defines_it():
    """Non-vacuity: the regex must match the one real definition."""
    assert len(COPY.findall(HOME.read_text(encoding="utf-8"))) >= 2
