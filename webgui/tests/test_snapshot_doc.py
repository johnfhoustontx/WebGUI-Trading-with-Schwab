"""The Symbol Snapshot board's document: the reference layout with live holes."""
import datetime as dt
import re
from zoneinfo import ZoneInfo

from pages import snapshot_doc as doc
from pages import snapshot_facts as sn
from test_snapshot_facts import NOW, _views

DOC = doc.document(data_url="/symbol/board/data?symbol=TSLA",
                   logo_url="/symbol/logo?symbol=TSLA",
                   asset_base="/static/snapshot", poll_sec=3,
                   pos_hex="#11aa55", neg_hex="#cc3322")

# Leaves the page does not print as text: a state or tone picks a style, the
# symbol is in the address, and the kind picks which card is drawn.
_NOT_TEXT = {"state", "symbol", "header.tone", "header.ext_tone", "stage.state", "left.kind",
             "flow.tone", "header.logo", "bull.check", "bull.dim",
             "bear.check", "bear.dim"}
# Lists and structures the server renders into a fragment or a graphic.
_RENDERED = {"header.metrics": "metrics", "stage.context": "context",
             "left.rows": "left_rows", "vol.bars": "vol_bars",
             "flow.rows": "flow_rows", "bull.lines": "bull", "bear.lines": "bear"}


def _board(**over):
    return sn.board("TSLA", _views(**over), public=False, now=NOW)


def _text_leaves(node, prefix=""):
    for key, value in node.items():
        path = f"{prefix}{key}"
        if isinstance(value, dict):
            yield from _text_leaves(value, path + ".")
        elif isinstance(value, str):
            yield path


def test_every_text_figure_has_a_place_in_the_document():
    keys = set(re.findall(r'data-k="([\w.]+)"', DOC))
    wanted = {p for p in _text_leaves(_board()) if p not in _NOT_TEXT
              and not p.startswith("stage.levels")}
    assert wanted <= keys, sorted(wanted - keys)


def test_every_list_has_a_holder_and_every_graphic_too():
    holders = set(re.findall(r'data-h="(\w+)"', DOC))
    assert set(_RENDERED.values()) | {"flow_counts"} <= holders
    assert set(re.findall(r'data-svg="(\w+)"', DOC)) == {"stage", "left", "gauge",
                                                        "spheres"}
    board = _board()
    assert set(doc.fragments(board)) == holders


def test_the_document_is_a_point_in_time_board_with_no_controls():
    low = DOC.lower()
    for banned in ("<input", "test a price", "fonts.googleapis", "fonts.gstatic",
                   "stock analysis and market insights",
                   "data:font", "data:image"):
        assert banned not in low, banned
    assert not re.search(r'data-k="[^"]*position', DOC)
    assert DOC.count("<script") == 1
    # The one control is the turned stage's way back.
    assert re.findall(r"<button[^>]*>([^<]*)</button>", DOC) == ["Reset view"]
    assert "http://" not in DOC.replace("http://www.w3.org", "") and "https://" not in DOC


def test_the_document_uses_what_it_was_given():
    assert "/symbol/board/data?symbol=TSLA" in DOC
    assert "/static/snapshot/bull.webp" in DOC and "/static/snapshot/bear.webp" in DOC
    assert DOC.count("/static/snapshot/barlow") == 6
    assert "#11aa55" in DOC and "#cc3322" in DOC
    assert "3000" in DOC


def test_a_data_url_cannot_break_out_of_the_script():
    bad = doc.document(data_url='/x?symbol="</script><b>', asset_base="/a",
                       poll_sec=3, pos_hex="#000000", neg_hex="#000000")
    assert bad.count("</script>") == 1


def test_fragments_escape_their_text():
    board = _board()
    board["header"]["metrics"][0]["value"] = "<b>&"
    board["bull"]["lines"] = ["Cash > debt & rising"]
    frag = doc.fragments(board)
    assert "&lt;b&gt;&amp;" in frag["metrics"]
    assert "Cash &gt; debt &amp; rising" in frag["bull"]


def test_fragments_of_the_reference_board():
    frag = doc.fragments(_board())
    assert frag["metrics"].count("Market cap") == 1 and "$1.56T" in frag["metrics"]
    assert frag["left_rows"].count("<dt") == 8
    assert 'data-t="pos"' in frag["left_rows"] and 'data-t="neg"' in frag["left_rows"]
    assert frag["vol_bars"].count('class="track"') == 3
    assert "width:54.20%" in frag["vol_bars"]
    assert frag["flow_rows"].count("<tr") == 3
    assert "3 call side" in frag["flow_counts"] and "1 put side" in frag["flow_counts"]
    assert "No case yet" in frag["bull"] and "No case yet" in frag["bear"]


def test_fragments_of_a_board_that_is_not_covered():
    board = sn.board("NOPE", _views(), public=False,
                     now=dt.datetime(2026, 12, 28, 10, 0, tzinfo=ZoneInfo("America/Chicago")))
    assert doc.fragments(board) == {}


def test_the_document_has_a_cold_state_of_its_own():
    html = doc.document(data_url="/symbol/board/data?symbol=TSLA", asset_base="/static/snapshot",
                        poll_sec=3, pos_hex="#00aa00", neg_hex="#aa0000")
    assert 'id="cold"' in html and "Waiting for data" in html
    assert "d.state === 'cold'" in html


def test_the_logo_is_a_picture_the_script_turns_on():
    assert '"/symbol/logo?symbol=TSLA"' in DOC
    assert 'id="lgi"' in DOC and "d.header.logo" in DOC
    # The letters stay in the document: they are what shows with no logo.
    assert re.search(r'id="lgt"[^>]*data-k="display"', DOC)


def test_a_logo_address_cannot_break_out_of_the_script():
    html = doc.document(data_url="/x", logo_url='"</script><script>alert(1)',
                        asset_base="/static/snapshot", poll_sec=3,
                        pos_hex="#11aa55", neg_hex="#cc3322")
    assert "</script><script>alert(1)" not in html


def test_each_case_card_has_its_reason_its_date_and_a_dimmed_look():
    for side in ("bull", "bear"):
        assert f'data-k="{side}.why"' in DOC and f'data-k="{side}.date"' in DOC
        assert f'id="{side}card"' in DOC
    assert ".cs.dim" in DOC and "classList.toggle('dim'" in DOC


def test_the_extended_move_sits_under_the_day_change_not_beside_it():
    """One stacked holder for the two: the price stays on its own line."""
    found = re.search(r'<div class="chg">(.*?)</div>', DOC)
    assert found, "no stacked holder"
    assert re.findall(r'data-k="([\w.]+)"', found.group(1)) == [
        "header.change", "header.ext"]
    assert re.search(r"\.chg\{[^}]*flex-direction:column", DOC)


# -- the stage that turns ------------------------------------------------------

def test_the_stage_script_is_in_the_document_and_is_handed_the_scene():
    assert "window.snStage = { mount: mount, unmount: unmount }" in DOC
    assert "window.snStage.mount(host, d.scene" in DOC
    assert "window.snStage.unmount(host)" in DOC
    assert 'id="turn" hidden' in DOC and 'id="home" type="button" hidden' in DOC


def test_a_scene_keeps_the_server_drawing_out_of_the_stage():
    assert "if (k !== 'stage' || !d.scene)" in DOC


def test_the_stage_script_holds_no_camera_and_escapes_what_it_writes():
    js = doc._STAGE_JS
    assert "</script" not in js.lower()
    assert "3.158041" not in js and "1080" not in js     # the camera comes with the scene
    assert "M = c.m; W = c.w; H = c.h" in js
    for written in ("esc(t)", "esc(b.label)", "esc(b.value)", "esc(l.label)",
                    "esc(l.price)", "esc(l.colour)", "esc(b.light)", "esc(b.dark)"):
        assert written in js, written
    assert "http://www.w3.org/2000/svg" in js and js.count("http") == 1


def test_the_notes_go_in_as_text():
    assert "e.textContent = n; notes.appendChild(e)" in DOC


def test_a_finger_on_a_narrow_upright_phone_scrolls_the_stage():
    assert "(max-width:480px) and (orientation:portrait)" in doc._STAGE_JS
    assert ".stage.live{touch-action:auto}" in DOC
