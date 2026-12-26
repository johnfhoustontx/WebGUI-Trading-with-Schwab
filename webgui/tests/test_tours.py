"""Tests for the narrated page tours (webgui/tours.py, static/tour/).

A tour rots three ways, and each fails here: a step pointing at a part of the
page that no longer carries its mark, a line edited without its recording being
redone, and the player growing a way to change the page it only points at.
"""
import ast
import inspect
import json
import pathlib
import re

import frame
import live_screens
import shell
import tours
from pages import guide

WEB = pathlib.Path(tours.__file__).resolve().parent
TOUR_DIR = WEB / "static" / "tour"


def _marks_in_source(src: str) -> set[str]:
    """Every key a source marks: string arguments of a ``tour_mark(...)`` call,
    and ``tour=`` keyword values (the Desk's ``_panel(..., tour="desk-...")``)."""
    keys = set()
    for node in ast.walk(ast.parse(src)):
        if not isinstance(node, ast.Call):
            continue
        name = getattr(node.func, "attr", getattr(node.func, "id", ""))
        if name == "tour_mark":
            # A key argument, or each branch of one (``"a" if x else "b"``).
            for a in node.args:
                branches = [a.body, a.orelse] if isinstance(a, ast.IfExp) else [a]
                keys.update(b.value for b in branches
                            if isinstance(b, ast.Constant) and isinstance(b.value, str))
        for kw in node.keywords:
            if kw.arg == "tour" and isinstance(kw.value, ast.Constant):
                keys.add(kw.value.value)
    return keys


def _marks_in(module) -> set[str]:
    return _marks_in_source(inspect.getsource(module))


def _page_marks() -> set[str]:
    """Marks anywhere under webgui/pages: a page's parts are often built by a
    sibling module (gamma's panels, the sentiment views), marked where built."""
    keys = set()
    for path in (WEB / "pages").rglob("*.py"):
        keys |= _marks_in_source(path.read_text(encoding="utf-8"))
    return keys


# ── content ────────────────────────────────────────────────────────────────
def test_every_tour_opens_with_the_shared_steps_and_ends_on_the_button():
    for route in tours.routes():
        steps = tours.tour_for(route)
        assert steps[:len(tours.OPENING)] == tours.OPENING, route
        assert steps[-1].key == tours.CLOSING_KEY, route
        page_steps = steps[len(tours.OPENING):-1]
        assert len(page_steps) >= 3, f"{route}: a tour needs 3+ steps of its own"
        assert len({s.key for s in steps}) == len(steps), f"{route}: a key twice"


def test_every_tour_is_for_a_published_page():
    published = {s.private_route for s in live_screens.SCREENS}
    for route in tours.routes():
        assert route in published, route
        assert route != guide.ROUTE


def test_a_route_with_no_tour_has_none():
    assert tours.tour_for("/no-such-page") == ()


def test_every_line_is_plain_and_short():
    for route in tours.routes():
        for step in tours.tour_for(route):
            words = len(step.text.split())
            assert 8 <= words <= 90, (route, step.key, words)
            assert step.text.strip() == step.text and step.text.endswith("."), step.key


# ── every step points at something that exists ────────────────────────────
def test_the_shared_steps_are_marked_in_the_frame():
    marked = _marks_in(frame)
    for step in tours.OPENING:
        assert step.key in marked, step.key
    # The Play tour button carries the closing step's mark.
    assert "tour_mark(btn, tours.CLOSING_KEY)" in inspect.getsource(frame)


def test_every_page_step_is_marked_on_its_page():
    marked = _page_marks()
    for route in tours.routes():
        shared = {s.key for s in tours.OPENING} | {tours.CLOSING_KEY}
        for step in tours.tour_for(route):
            if step.key not in shared:
                assert step.key in marked, f"{route}: '{step.key}' is not marked"


def test_a_mark_is_an_attribute_and_nothing_else():
    from nicegui import ui
    with ui.card():
        el = ui.label("x")
    assert tours.tour_mark(el, "k") is el
    assert el.props.get("data-tour") == "k"


# ── the recordings match the words ─────────────────────────────────────────
def test_the_manifest_on_disk_matches_the_tours():
    on_disk = json.loads((TOUR_DIR / "manifest.json").read_text(encoding="utf-8"))
    assert on_disk == tours.manifest(), (
        "webgui/tours.py changed: run tools/build_tour_audio.py and commit the "
        "results")


def test_every_line_has_its_recording_and_nothing_else_is_kept():
    wanted = {step["clip"] for steps in tours.manifest()["tours"].values()
              for step in steps}
    have = {p.name for p in (TOUR_DIR / "audio").glob("*")}
    assert wanted <= have, sorted(wanted - have)
    assert have <= wanted, f"orphan clips: {sorted(have - wanted)}"
    for name in wanted:
        assert (TOUR_DIR / "audio" / name).stat().st_size > 2000, name


def test_a_changed_line_or_voice_is_a_new_recording():
    a = tours.clip_id("Hello.")
    assert tours.clip_id("Hello!") != a
    assert tours.clip_id("Hello.", voice="en-US-AndrewNeural") != a
    assert tours.clip_id("Hello.", rate="+8%") != a
    assert re.fullmatch(r"[0-9a-f]{16}", a)


# ── the player only points ─────────────────────────────────────────────────
def test_the_player_never_operates_the_page():
    js = (TOUR_DIR / "tour.js").read_text(encoding="utf-8")
    for forbidden in (".click(", "dispatchEvent", ".submit(", ".value =",
                      "XMLHttpRequest", "WebSocket", "eval(", "innerHTML"):
        assert forbidden not in js, forbidden
    fetches = re.findall(r"fetch\(([^)]*)\)", js)
    assert fetches == ['BASE + "manifest.json", { cache: "no-cache" }'], fetches


def test_the_player_starts_only_when_asked():
    js = (TOUR_DIR / "tour.js").read_text(encoding="utf-8")
    boot = js[js.index("function boot("):]
    boot = boot[:boot.index("\n  }\n")]
    assert 'q.get("tour") !== "1"' in boot and "offer(" in boot
    assert "begin(" not in boot and "start(" not in boot.replace("offer(", "")


def test_the_content_module_reads_nothing():
    tree = ast.parse(inspect.getsource(tours))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module)
    assert imported <= {"__future__", "hashlib", "urllib.parse", "dataclasses"}, imported


def test_the_recorder_never_runs_in_the_web_processes():
    for module in ("main", "live_main", "frame"):
        src = (WEB / f"{module}.py").read_text(encoding="utf-8")
        assert "build_tour_audio" not in src, module
    assert "edge_tts" not in inspect.getsource(tours)


# ── the way in ─────────────────────────────────────────────────────────────
def test_the_guide_link_opens_the_page_with_its_tour_offered():
    assert tours.tour_href("/desk", "/desk") == "/desk?tour=1"
    tours.SAMPLE_QUERY["/x"] = "symbol=SPY"
    try:
        assert tours.tour_href("/x", "/y") == "/y?symbol=SPY&tour=1"
    finally:
        del tours.SAMPLE_QUERY["/x"]


def _links(host):
    from nicegui import ui
    return [(e.text, e.props.get("href")) for e in host.descendants()
            if isinstance(e, ui.link)]


def test_the_guide_offers_a_tour_only_where_one_exists():
    from nicegui import ui
    shell.publish(live_screens.PUBLIC_ROUTES)
    watch = []
    try:
        with ui.card():
            tiles = guide._Tiles()
            tiles.show("")
        for route in list(tiles.found):       # one page's details at a time
            tiles.pick(route)
            watch += [href for text, href in _links(tiles.panel)
                      if text == "Watch the tour"]
    finally:
        shell.unpublish()
    expected = sorted(tours.tour_href(r, live_screens.PUBLIC_ROUTES[r])
                      for r in tours.routes())
    assert sorted(watch) == expected


def test_the_frame_loads_the_player_only_on_a_page_with_a_tour(monkeypatch):
    calls = []
    monkeypatch.setattr(frame.ui, "add_head_html", lambda h: calls.append(h))
    monkeypatch.setattr(frame.ui, "add_body_html", lambda h: calls.append(h))
    frame._mount_tour("/no-such-page")
    assert calls == []
    frame._mount_tour("/desk")
    assert any("/static/tour/tour.js?v=" in c for c in calls)
    assert any('NSTour.boot("/desk")' in c for c in calls)
