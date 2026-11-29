"""Tier 1 may import shared.news_format because it imports nothing at all.

The same pinned-set rule as test_console_read_tier1.py, run in a FRESH
interpreter. It also pins that the page and the service print one money figure.
"""
import pathlib
import subprocess
import sys

REPO = pathlib.Path(__file__).resolve().parents[2]

# If shared.news_format gains an import, this set and CLAUDE.md's allow-list
# sentence for it change together.
EXPECTED = {"shared", "shared.news_format"}
REQUIRED = {"shared.news_format"}

PROBE = r"""
import sys
sys.path.insert(0, r"%s")
before = set(sys.modules)
import shared.news_format
new = set(sys.modules) - before
print("NEW:" + ",".join(sorted(new)))
""" % REPO


def test_news_format_imports_only_its_pinned_set():
    r = subprocess.run([sys.executable, "-c", PROBE], cwd=REPO,
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    line = r.stdout.strip()
    assert line.startswith("NEW:"), r.stdout
    new = set(filter(None, line[len("NEW:"):].split(",")))
    assert new <= EXPECTED, sorted(new - EXPECTED)
    assert REQUIRED <= new, sorted(REQUIRED - new)


def test_the_page_prints_the_shared_figure():
    from pages import news_view
    from shared import news_format
    assert news_view._money is news_format.money
    assert news_format.money(999_600) == "$1.0M"
    assert news_format.money(136_400_000) == "$136.4M"
    assert news_format.money(-1_500) == "-$2K"
    assert news_format.money(12) == "$12"
    src = (REPO / "services/news_svc/impact.py").read_text(encoding="utf-8")
    assert "_MONEY_UNITS" not in src
    assert "from shared.news_format import money" in src
