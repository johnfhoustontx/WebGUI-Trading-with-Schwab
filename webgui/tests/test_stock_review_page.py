"""The Stock Calls Review page (webgui/pages/stock_review.py) and its file route.

The reviews are written by tools/weekly_stock_review.py; the page only lists the
archive folder and frames the chosen week's report.html.
"""
from nicegui import ui

import page_help
import screen_names
from pages import stock_review


def _week(root, name):
    d = root / name
    d.mkdir(parents=True)
    (d / "report.html").write_text("<p>review</p>", encoding="utf-8")


def _render(monkeypatch, root):
    monkeypatch.setattr(stock_review, "ARCHIVE_ROOT", root)
    with ui.card() as host:
        stock_review.render()
    return host


def test_the_archive_is_the_one_the_tool_writes_to():
    assert stock_review.ARCHIVE_ROOT.parts[-3:] == ("webgui", "data", "stock_review")


def test_weeks_newest_first_and_only_written_ones(tmp_path):
    for name in ("2026-W52", "2027-W01", "2026-W50"):
        _week(tmp_path, name)
    (tmp_path / "2027-W02").mkdir()
    assert stock_review.archive_weeks(tmp_path) == ["2027-W01", "2026-W52", "2026-W50"]


def test_report_file_refuses_a_bad_week_before_touching_disk(tmp_path):
    _week(tmp_path, "2027-W01")
    assert stock_review.report_file("2027-W01", tmp_path).name == "report.html"
    for bad in ("../2027-W01", "2027-W01\n", "", None, "2027-W1", "2027-W09"):
        assert stock_review.report_file(bad, tmp_path) is None


def test_empty_archive_says_when_the_first_one_comes(monkeypatch, tmp_path):
    host = _render(monkeypatch, tmp_path)
    texts = [str(getattr(e, "text", "")) for e in host.descendants()]
    assert stock_review.EMPTY_TEXT in texts
    assert not [e for e in host.descendants() if e.tag == "iframe"]


def test_the_newest_week_is_framed_sandboxed(monkeypatch, tmp_path):
    _week(tmp_path, "2026-W52")
    _week(tmp_path, "2027-W01")
    host = _render(monkeypatch, tmp_path)
    frames = [e for e in host.descendants() if e.tag == "iframe"]
    assert len(frames) == 1
    assert frames[0]._props["src"] == "/stock-review/file?week=2027-W01"
    assert frames[0]._props["sandbox"] == ""


def test_the_file_route_serves_the_document_and_404s_the_rest(monkeypatch, tmp_path):
    import main
    _week(tmp_path, "2027-W01")
    monkeypatch.setattr(stock_review, "ARCHIVE_ROOT", tmp_path)
    assert main._serve_stock_review("2027-W01").body == b"<p>review</p>"
    assert main._serve_stock_review("2026-W01").status_code == 404
    assert main._serve_stock_review("../x").status_code == 404


def test_the_words_never_call_the_score_a_chance():
    """Confidence is a score of how the call is holding up. The page note and
    the hover guide both say it is not a measured chance."""
    for text in (stock_review.NOTE, page_help.HELP_MD["/stock-review"]):
        flat = " ".join(text.replace("*", "").split())
        assert "not a measured chance of profit" in flat
    assert screen_names.name("/stock-review") == "Stock Calls Review"
