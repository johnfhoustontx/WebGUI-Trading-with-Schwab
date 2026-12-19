"""The Desk summary is the published report's own highlights.

The fixture reproduces the markup ``render.build`` (the report tooling, outside
this repo) emits: a style block full of selector names, a page head, the slot
chip, an ``h1`` with coloured number spans and entities, and one ``h2`` per
section followed by a lede.
"""
from services.market_svc import report_summary as rs

_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>NeuralStrike Market close Assessment 2026-09-14</title>
<style>h1 { font-size: 20pt } h2 { color: red } .slotchip { x: y }</style></head><body>
<div class="pagehead"><div class="meta">Market Assessment &middot; Market close</div></div>
<div class="slotchip">Market close &middot; 16:20 CT</div><a class="pdfbtn" href="x.pdf" download>Download PDF</a>
<h1>A rotation, not a rout: software <span class="mono" style="color:#00E5A0">+5.21%</span>,
 chips <span class="mono" style="color:#FF4D6D">&minus;4.32%</span></h1>
<p class="dek">SPX closed lower.</p>
{sections}
</body></html>"""


def _section(title):
    return (f'<section class="sec"><div class="avoid"><div class="sechead">'
            f'<p class="eyebrow">01 &middot; Macro</p><h2>{title}</h2>'
            f'<p class="lede">Lede text.</p></div><p>Body</p></div></section>')


def _page(*titles):
    return _PAGE.replace("{sections}", "".join(_section(t) for t in titles))


def test_headline_highlights_and_provenance():
    p = rs.parse_report(_page("Chips broke", "Software &amp; staples ripped"),
                        "2026-09-14 5 close 16:20CT\n")
    assert p["headline"] == "A rotation, not a rout: software +5.21%, chips −4.32%"
    assert p["highlights"] == ["Chips broke", "Software & staples ripped"]
    assert (p["slot"], p["slot_label"], p["report_date"], p["as_of"]) == (
        "close", "Market close", "2026-09-14", "16:20 CT")
    assert p["report_url"].endswith("/report.html")


def test_the_frame_address_is_the_report_itself_versioned_by_the_report():
    """The Desk frames the report in a dialog. ``report.html`` is itself a
    frame around ``reports/latest.html``, so the dialog takes the report
    directly. The file name never changes, so the address carries the report's
    own stamp: a dialog left open across a new report must reload, not show the
    old one under the new report's name."""
    close = rs.parse_report(_page("Chips broke"), "2026-09-14 5 close 16:20CT\n")
    assert close["frame_url"] == (
        f"https://{rs.SITE_HOST}/reports/latest.html?v=2026-09-14-close#ns-framed")
    midday = rs.parse_report(_page("Chips broke"), "2026-09-14 4 midday 12:05CT\n")
    assert midday["frame_url"] != close["frame_url"]
    assert midday["frame_url"].endswith("?v=2026-09-14-midday#ns-framed")


def test_the_frame_address_has_no_version_when_the_stamp_is_unknown():
    for stamp in ("", "2026-09-14", "garbage"):
        p = rs.parse_report(_page("Chips broke"), stamp)
        assert p["frame_url"] == f"https://{rs.SITE_HOST}/reports/latest.html#ns-framed", stamp


def test_the_version_is_built_from_safe_characters_only():
    p = rs.parse_report(_page("Chips broke"), '2026-09-14 5 clo"se&x=1 16:20CT')
    assert p["frame_url"] == f"https://{rs.SITE_HOST}/reports/latest.html#ns-framed"


def test_the_published_payload_fits_its_contract():
    from shared.contracts.market import MarketSummary
    p = rs.parse_report(_page("Chips broke"), "2026-09-14 5 close 16:20CT\n")
    assert MarketSummary(**p).frame_url == p["frame_url"]


def test_at_most_five_highlights_in_report_order():
    titles = [f"Point {i}" for i in range(1, 7)]
    assert rs.parse_report(_page(*titles))["highlights"] == titles[:5]
    assert rs.MAX_HIGHLIGHTS == 5


def test_a_report_without_sections_falls_back_to_its_headline():
    p = rs.parse_report(_page())
    assert p["highlights"] == [p["headline"]]


def test_inline_markup_inside_a_headline_does_not_end_it_early():
    p = rs.parse_report(_page("Walls <b>stepped</b> down<br>under price"))
    assert p["highlights"] == ["Walls stepped down under price"]


def test_not_a_report_is_none():
    assert rs.parse_report("") is None
    assert rs.parse_report("<html><body><p>502 Bad Gateway</p></body></html>") is None


def test_read_report_off_disk(tmp_path):
    assert rs.read_report(tmp_path) is None
    assert rs.report_stamp(tmp_path) is None
    (tmp_path / "latest.html").write_text(_page("Chips broke"), encoding="utf-8")
    p = rs.read_report(tmp_path)
    assert p["highlights"] == ["Chips broke"] and p["slot"] == ""
    assert rs.report_stamp(tmp_path) is not None


def test_the_report_lives_under_the_served_site_root():
    from repo_paths import SITE_ROOT
    assert rs.REPORTS_DIR == SITE_ROOT / "reports"


def test_read_report_carries_the_files_own_publish_time(tmp_path):
    """The Desk glows on this, so it is the FILE's time: a restart that
    republishes the same report must not make it read as new."""
    import os
    page = tmp_path / "latest.html"
    page.write_text(_page("Chips broke"), encoding="utf-8")
    os.utime(page, (1_760_000_000, 1_760_000_000))
    assert rs.read_report(tmp_path)["published_ts"] == 1_760_000_000
    assert rs.read_report(tmp_path)["published_ts"] == 1_760_000_000


# ── the six-page format (sixpage.build in the report tooling, since 2026-12-19) ──
# Page 1's markup as the renderer emits it: a chip with data attributes, the
# thesis block, and the calls table with a meter in its middle cell. Later pages
# carry h2 page titles that must NOT become the highlights.
_SIX = """<!doctype html><html lang="en"><head><style>.ns-thesis { x: y }</style></head><body>
<section class="pg"><header class="hdr"><div class="word">NEURAL<span>STRIKE</span></div>
<div class="hdr-r slotchip" data-label="Market close" data-as-of="15:10 CT">Market close &middot; Fri 18 Dec 2026 &middot; 15:10 CT</div></header>
<div class="eb">Executive summary</div><h1 class="pt p1">Constructive, not convinced: the rally has to hold.</h1>
<div class="panel thesis">
<div class="tw"><div class="tl">Thesis</div><div class="tt ns-thesis">The S&amp;P 500 holds above 7,250 at Monday&#x27;s close. Confidence: 58%.</div></div>
<div class="tw"><div class="tl">Why</div><div class="tt ns-why">Price and breadth confirmed. Credit did not.</div></div>
<div class="tw"><div class="tl">Wrong if</div><div class="tt ns-wrong_if">Monday closes at or below 7,250.</div></div></div>
<h3>Five calls for Monday&#x27;s close</h3>
<table class="t"><thead><tr><th scope="col">Call</th><th scope="col">Confidence</th><th scope="col">Invalidated if</th></tr></thead><tbody>
<tr class="ns-call" data-id="CL1" data-confidence="58"><th scope="row" class="cn">S&amp;P 500 closes above 7,250</th>
<td><div class="mt"><span class="cv">58%</span><span class="cm"><i></i><b></b></span></div></td>
<td class="sub ns-invalid">Monday close at or below 7,250.</td></tr>
<tr class="ns-call" data-id="CL2" data-confidence="52"><th scope="row" class="cn">Chip stocks (SMH) close higher</th>
<td><div class="mt"><span class="cv">52%</span></div></td><td class="sub ns-invalid">SMH closes below 469.80.</td></tr>
</tbody></table></section>
<section class="pg"><h2 class="pt">Five of nine reads confirm the rally.</h2></section>
</body></html>"""


def test_six_page_report_summary_is_its_page_one():
    p = rs.parse_report(_SIX, "2026-12-18 5 close 15:10CT\n")
    assert p["headline"] == "Constructive, not convinced: the rally has to hold."
    assert (p["slot_label"], p["as_of"]) == ("Market close", "15:10 CT")
    assert p["thesis"] == "The S&P 500 holds above 7,250 at Monday's close. Confidence: 58%."
    assert p["why"] == "Price and breadth confirmed. Credit did not."
    assert p["wrong_if"] == "Monday closes at or below 7,250."
    assert p["calls"] == [
        {"call": "S&P 500 closes above 7,250", "confidence": 58,
         "invalidated_if": "Monday close at or below 7,250."},
        {"call": "Chip stocks (SMH) close higher", "confidence": 52,
         "invalidated_if": "SMH closes below 469.80."}]
    assert p["highlights"] == [
        "Thesis: The S&P 500 holds above 7,250 at Monday's close. Confidence: 58%.",
        "Why: Price and breadth confirmed. Credit did not.",
        "Wrong if: Monday closes at or below 7,250.",
        "S&P 500 closes above 7,250 (58%)",
        "Chip stocks (SMH) close higher (52%)"]


def test_six_page_payload_survives_its_contract():
    """The contract drops a field it does not declare: the thesis and calls must
    be declared, or the cache carries none of them."""
    from shared.contracts.market import MarketSummary
    p = rs.parse_report(_SIX, "2026-12-18 5 close 15:10CT\n")
    dumped = MarketSummary(**p).model_dump()
    assert dumped["thesis"] == p["thesis"] and dumped["wrong_if"] == p["wrong_if"]
    assert dumped["calls"] == p["calls"]


def test_a_section_report_has_no_thesis_or_calls():
    p = rs.parse_report(_page("Chips broke"), "2026-09-14 5 close 16:20CT\n")
    assert (p["thesis"], p["why"], p["wrong_if"], p["calls"]) == ("", "", "", [])


def test_a_call_row_with_a_bad_confidence_is_skipped():
    page = _SIX.replace('data-confidence="52"', 'data-confidence="lots"')
    assert [c["confidence"] for c in rs.parse_report(page)["calls"]] == [58]
