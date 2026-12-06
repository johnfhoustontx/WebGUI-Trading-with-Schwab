"""One disclaimer, worded once (audit UI-17/22, the owner's wording 2026-12-06).

The audit found three wordings: the site's "no orders are transmitted to any
broker", the console's "for informational purposes only · not financial
advice", and the glossary's split sentence. The words now live in
``shared/site_nav.py`` (``DISCLAIMER``, ``DISCLAIMER_SHORT``, ``FOOTER_TEXT``)
and every surface takes them from there. This test fails on an old wording
growing back anywhere a visitor or the owner reads it.
"""
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]

# The retired phrasings. The briefing prompts in options_svc/compute.py TELL
# Claude to leave out "'not financial advice' notes": that is an instruction
# about boilerplate, not a disclaimer, and it is quoted, so it is excluded by
# matching the capitalised and the site's own spellings only.
RETIRED = ("NOT FINANCIAL ADVICE", "INFORMATIONAL PURPOSES ONLY",
           "transmitted to any broker")
SCANNED = ("webgui", "services", "shared", "deploy/site")
SKIP_PARTS = {"tests", "__pycache__", "node_modules", ".venv", "data"}


def _sources():
    for top in SCANNED:
        for path in (ROOT / top).rglob("*"):
            if path.suffix not in {".py", ".html", ".js", ".css"}:
                continue
            if SKIP_PARTS & set(path.relative_to(ROOT).parts):
                continue
            yield path


def test_no_retired_disclaimer_wording_survives():
    found = [f"{p.relative_to(ROOT).as_posix()}: {w}" for p in _sources()
             for w in RETIRED if w in p.read_text(encoding="utf-8", errors="replace")]
    assert found == []


def test_the_console_takes_the_short_disclaimer_from_the_one_place():
    """The console page and its pushed image are not the site, so they take the
    sentence without "This site places no orders"."""
    for rel in ("webgui/pages/console_page.py", "services/options_svc/market_console.py"):
        src = (ROOT / rel).read_text(encoding="utf-8")
        assert "site_nav.DISCLAIMER_SHORT" in src, rel


def test_the_one_disclaimer_reads_as_the_owner_chose():
    import sys
    sys.path.insert(0, str(ROOT))
    from shared import site_nav
    assert site_nav.DISCLAIMER_SHORT == "Educational and simulation software, not investment advice."
    assert site_nav.DISCLAIMER == site_nav.DISCLAIMER_SHORT + " This site places no orders."
    assert site_nav.FOOTER_TEXT.endswith(site_nav.DISCLAIMER)
