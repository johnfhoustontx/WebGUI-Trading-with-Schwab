"""The page-to-shell seam, and the reason it is a module of its own.

``pages/options/gamma.py`` used to do ``import main``. In a SECOND NiceGUI
process that executes main.py's module body, and that body registers every
``@_page`` route -- so a public live process importing it would serve
``/terminate`` (Stop All Services) and ``/settings`` to the internet, silently,
while looking entirely correct.

These tests pin the seam as a leaf module both entrypoints can provide.
"""
import ast
import pathlib
import re

import shell

_PAGES = pathlib.Path(__file__).resolve().parents[1] / "pages"


def _imports_main(path: pathlib.Path) -> bool:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            if any(a.name == "main" for a in node.names):
                return True
        if isinstance(node, ast.ImportFrom) and node.module == "main":
            return True
    return False


def test_no_page_imports_main():
    """THE GUARD THAT KEEPS /terminate OFF THE PUBLIC ORIGIN.

    A page that imports ``main`` cannot be rendered by any entrypoint other than
    main.py without dragging the whole route table along. Every page reaches the
    shell through ``shell.py`` instead."""
    offenders = [p.relative_to(_PAGES).as_posix()
                 for p in _PAGES.rglob("*.py") if _imports_main(p)]
    assert offenders == [], (
        f"these pages import main and so cannot be served by the live "
        f"process: {offenders}")


def test_the_seam_exposes_what_the_pages_actually_call():
    import shell
    for name in ("subtab_slot", "bind_breadcrumb_leaf",
                 "set_breadcrumb_leaf", "_view_name", "play_alert",
                 "publish", "unpublish", "is_public", "may_enqueue"):
        assert hasattr(shell, name), f"shell.py is missing {name}"


def test_main_still_exposes_the_seam_for_backwards_compatibility():
    """main.py re-exports the seam so anything still reaching for
    ``main.set_breadcrumb_leaf`` keeps working."""
    import main
    import shell
    assert main.subtab_slot is shell.subtab_slot
    assert main.set_breadcrumb_leaf is shell.set_breadcrumb_leaf
    assert main.play_alert is shell.play_alert


def test_the_layout_mutates_the_seam_state_it_no_longer_owns():
    """``_layout`` fills ``_SUBTAB_SLOT``/``_breadcrumb_leaf`` in place.

    The re-export binds the SAME dict objects, so a page calling
    ``shell.subtab_slot()`` sees what main's ``_layout`` just wrote. Rebinding
    either name in main (``_SUBTAB_SLOT = {...}``) would break that silently --
    no test would fail, the subtab row would just stop mounting."""
    import main
    import shell
    assert main._SUBTAB_SLOT is shell._SUBTAB_SLOT
    assert main._breadcrumb_leaf is shell._breadcrumb_leaf


# --- the page-level CSS both entrypoints inject -----------------------------

def test_the_shared_page_css_lives_in_the_shell():
    """``main._TABLE_CSS`` styled a widget the PAGE mounts, from a module the
    public entrypoint may not import — so /opportunity and /flow published
    without sticky headers, and /net-premium's group picker without its pill
    shape. Same seam, same reason as ``play_alert``."""
    import shell
    assert ".q-table thead tr th" in shell.TABLE_CSS
    assert ".q-table__middle { max-height: 65vh; }" in shell.TABLE_CSS
    assert ".compact-subtabs .q-tab" in shell.SUBTAB_CSS


def test_main_re_exports_the_table_css_under_its_old_name():
    """``main._TABLE_CSS`` has been reachable since 2026-06; the move keeps it,
    bound to the very same string."""
    import main
    import shell
    assert main._TABLE_CSS is shell.TABLE_CSS
    assert main.SUBTAB_CSS is shell.SUBTAB_CSS


def test_the_private_layout_still_injects_both_shared_blocks():
    """main.py must behave IDENTICALLY. Read off ``_layout``'s own source, so a
    constant that is merely imported and never injected fails."""
    import ast
    import inspect
    import main
    tree = ast.parse(inspect.getsource(main._layout).lstrip())
    injected = [n.args[0].id
                for n in ast.walk(tree)
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                and n.func.attr == "add_css" and n.args
                and isinstance(n.args[0], ast.Name)]
    assert "TABLE_CSS" in injected, "the private app lost its sticky table headers"
    assert "SUBTAB_CSS" in injected, "the private app lost its subtab row styling"
    assert "_NAV_CSS" in injected, "the nav chrome must stay with main"


def _rules_only(css: str) -> str:
    """``css`` with its ``/* ... */`` comments removed.

    ``_NAV_CSS`` keeps a comment SAYING where the subtab rules went, which is
    the note a reader wants and is not a rule. The tests below are about what
    the browser is served."""
    import re
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def test_the_moved_rules_are_gone_from_the_nav_block():
    """Non-vacuity for the test above: a copy left behind in ``_NAV_CSS`` would
    make every assertion here pass while the duplication silently drifted."""
    import main
    nav = _rules_only(main._NAV_CSS)
    assert ".q-table" not in nav
    assert ".compact-subtabs" not in nav


def test_the_nav_only_css_did_not_follow_the_pages_out():
    """What was deliberately LEFT, and why: the rail, the top tab strip, the
    page-help tooltips, the market-status pill, the brand lockup and the header
    padding all style chrome the public process never mounts. Shipping rules for
    elements that do not exist is how a "shared" module becomes main.py again."""
    import main
    import shell
    shared = shell.TABLE_CSS + shell.SUBTAB_CSS + shell.PANEL_SCROLL_CSS
    nav = _rules_only(main._NAV_CSS)
    for selector in (".nav-drawer", ".compact-tabs", ".flush-panels",
                     ".q-tooltip.help-tip", ".mkt-pill", ".brand-mark",
                     ".q-header"):
        assert selector in nav, f"{selector} vanished from _NAV_CSS"
        assert selector not in shared, f"{selector} is nav chrome; it must stay in main"


def test_the_shell_stays_a_leaf_module():
    """``shell.py`` is imported by every page AND by the public entrypoint, so
    what it imports is what they all pay. The CSS moved as plain strings; if it
    ever needs ``theme`` or a page module, that is a decision to take
    deliberately, not to discover.

    ⚠ THAT DECISION WAS TAKEN ON 2026-09-09, and this is the record of it. The
    brand lockup moved here so the public header could draw it without
    ``import main``, and a lockup is not a plain string: it reads
    ``[brand]`` out of ``pages.options.theme``, escapes the configured name
    with ``html``, resolves the mark against the static tree with ``pathlib``,
    and asks ``repo_paths`` whether to add the DEV chip. Only ``theme`` is new
    weight -- ``repo_paths`` arrives with it either way, and the other two are
    stdlib. The list stays CLOSED: an addition is still a decision, and a page
    module (or ``bus_client``, or ``app_settings``) appearing here would mean
    the seam had started becoming main.py again."""
    import ast
    import pathlib
    src = pathlib.Path(__file__).resolve().parents[1] / "shell.py"
    roots = set()
    for node in ast.walk(ast.parse(src.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            roots |= {a.name.split(".")[0] for a in node.names}
        if isinstance(node, ast.ImportFrom) and node.module:
            roots.add(node.module.split(".")[0])
    assert roots == {"html", "nicegui", "pages", "pathlib", "repo_paths"}, \
        f"shell.py grew imports: {sorted(roots)}"


# --- the brand lockup, which BOTH entrypoints draw ---------------------------

def test_the_brand_builders_live_in_the_shell():
    """Same seam, same reason as ``play_alert`` and ``TABLE_CSS``.

    The public live screens carried no branding at all until 2026-09-09 -- the
    app name reached them only through the browser TAB TITLE, which a stranger
    opening a published screen full-bleed never reads. Giving them a header meant
    the lockup builders had to be reachable from a process that may never
    ``import main``.

    ⚠ ``__module__``, not merely ``hasattr``. The failure this guards against is
    the lazy repair -- a ``from main import brand_lockup_html`` at the top of
    ``shell.py`` would satisfy every other assertion in this file and in
    ``test_live_main.py`` while putting the entire app route table back into the
    public process. (``test_the_shell_stays_a_leaf_module`` would catch that
    particular spelling; this catches it by NAME rather than by import list.)"""
    import shell
    for fn in (shell.brand_mark_src, shell.brand_lockup_html):
        assert callable(fn)
        assert fn.__module__ == "shell", \
            f"{fn.__name__} is defined in {fn.__module__}, not the seam"


def test_main_re_exports_the_brand_builders():
    """``main.brand_lockup_html`` has been reached for by that name since the
    header was built. The move to the seam keeps it bound to the very same
    function."""
    import main
    import shell
    assert main.brand_lockup_html is shell.brand_lockup_html
    assert main.brand_mark_src is shell.brand_mark_src


def test_both_entrypoints_resolve_the_mark_against_one_static_tree():
    """``main._STATIC_DIR`` is what the app MOUNTS at ``/static``;
    ``shell._STATIC_DIR`` is what ``brand_mark_src`` checks a ``[brand].mark``
    against. Two paths for one directory would drift, and the failure would be
    a lockup that renders its mark on one origin and drops it on the other --
    so main takes the shell's rather than recomputing its own."""
    import main
    import shell
    assert main._STATIC_DIR is shell._STATIC_DIR
    assert (shell._STATIC_DIR / "img").is_dir()


# --- the screenshot session, RETIRED with the site's Gallery (2026-10-24) ------
def test_hiding_follows_the_origin_alone(monkeypatch):
    """A screenshot cookie once made the PRIVATE app hide non-public content,
    because the Gallery published its pictures. That page is gone, so only the
    public origin hides."""
    monkeypatch.setattr(shell, "is_public", lambda: False)
    assert shell.hides_non_public() is False
    monkeypatch.setattr(shell, "is_public", lambda: True)
    assert shell.hides_non_public() is True


def test_no_screenshot_cookie_is_honoured():
    """The ``ns_capture`` cookie suppressed the reconnect banner. Nothing sets
    it now, and a leftover reader would let anyone who sets it by hand hide the
    one warning that says the trading UI stopped updating."""
    for name in ("shell.py", "frame.py", "main.py", "live_main.py"):
        src = (pathlib.Path(__file__).resolve().parents[1] / name).read_text(encoding="utf-8")
        # Whole words: main.py's ``options_captured_page`` contains the letters.
        assert not re.search(r"\b(ns_capture|CAPTURE_COOKIE)\b", src), name


# --- the panel scroll CSS ----------------------------------------------------
# A Desk panel is a set of CSS grids sharing one `grid-template-columns` of
# `minmax()` tracks, and a grid never shrinks a track below its floor. Handed
# less width than the floors add up to, the panel does not reflow: its rows
# paint out through the card, and once the page's padding chain is used up the
# DOCUMENT scrolls sideways — which loses the panel heading AND the row's
# identity column. These pin the CSS that contains the scroll at the panel and
# keeps the identity cell in place while the numbers move under it.

def test_the_panel_scroll_css_contains_overflow_at_the_panel_not_the_page():
    css = shell.PANEL_SCROLL_CSS
    assert "overflow-x: auto" in css
    # ⚠ never on body/html: containing it at the panel is the entire point.
    assert "body" not in css and "html" not in css


def test_the_identity_cell_is_sticky_and_opaque():
    """A sticky cell with no background paints the scrolling numbers straight
    through it, which reads as corruption rather than as a pinned column."""
    css = shell.PANEL_SCROLL_CSS
    assert "position: sticky" in css and "left: 0" in css
    assert "background" in css and "z-index" in css


def _declarations(css: str) -> dict:
    """``{selector: "decls"}`` for one flat stylesheet, comments stripped."""
    out = {}
    for rule in _rules_only(css).split("}"):
        if "{" not in rule:
            continue
        selector, decls = rule.split("{", 1)
        out[selector.strip()] = decls.strip()
    return out


def test_the_pin_and_its_backdrop_each_carry_their_own_sticky():
    """⚠ Non-vacuity for the test above, and it caught a real hole.

    The pin is TWO rules — the identity cell, and the ``::after`` that paints
    the row-height backdrop under it — and every property the substring test
    looks for appears in both. Deleting ``position: sticky; left: 0`` from the
    CELL therefore left the assertions above passing while the symbol scrolled
    away from the backdrop that was supposed to sit behind it. Each rule has to
    be read on its own."""
    decls = _declarations(shell.PANEL_SCROLL_CSS)
    cell = decls[".ns-panel-row > :first-child"]
    backdrop = next(d for s, d in decls.items() if s.endswith(".ns-panel-row::after"))
    for name, rule in (("cell", cell), ("backdrop", backdrop)):
        assert "position: sticky" in rule, f"the {name} stopped pinning"
        assert "left: 0" in rule, f"the {name} has nothing to pin against"
        assert "z-index:" in rule, f"the {name} lost its paint order"
    assert "background:" in backdrop, "the backdrop went see-through"
    # ⚠ And the CELL must stay transparent: a background there is the row's
    # OWN height at most, so it cannot cover a two-line stack beside it, and it
    # would paint over the backdrop that can.
    assert "background" not in cell, "the cell must not paint its own ground"


def _add_css_args(path, func_name: str) -> list[str]:
    """Every ``ui.add_css(X)`` argument inside ``func_name`` of ``path``.

    ⚠ Parses the FILE; deliberately does not import it. ``live_main``'s module
    body installs the public origin's read-only layers — it freezes
    ``app_settings`` and puts ``bus_client`` in read-only mode — before it
    imports a single page, by design. Importing it here to reach ``_render``
    leaves those on for every test that runs afterwards in the same process;
    measured, it turned two unrelated ``test_desk`` render tests red. The
    neighbouring ``test_the_public_origin_never_suppresses_its_own_chrome``
    reads that file as text for its own reasons, and ``test_live_main.py``
    runs it in a fresh interpreter — nothing in this suite imports it.

    ``main._layout`` writes ``ui.add_css(TABLE_CSS)`` (a Name) and
    ``live_main._render`` writes ``ui.add_css(shell.TABLE_CSS)`` (an Attribute),
    so both shapes have to be read or the test passes vacuously on one file."""
    import ast
    tree = ast.parse(pathlib.Path(path).read_text(encoding="utf-8"))
    func = next(n for n in ast.walk(tree)
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                and n.name == func_name)
    out = []
    for node in ast.walk(func):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "add_css" and node.args):
            arg = node.args[0]
            if isinstance(arg, ast.Name):
                out.append(arg.id)
            elif isinstance(arg, ast.Attribute):
                out.append(arg.attr)
    return out


def test_both_entrypoints_inject_the_panel_scroll_css():
    """⚠ BOTH, or the public and private Desks drift.

    The published /desk renders the very same page module, so a panel that
    scrolls in the app and clips on live.neuralstrike.co is the one failure this
    design promised not to introduce. Read off each entrypoint's OWN source, so
    a constant that is merely imported and never injected fails."""
    webgui = pathlib.Path(__file__).resolve().parents[1]
    assert "PANEL_SCROLL_CSS" in _add_css_args(webgui / "main.py", "_layout"), \
        "the private app's panels lost their scroll containers"
    assert "PANEL_SCROLL_CSS" in _add_css_args(webgui / "live_main.py", "_render"), \
        "the public live screens' panels lost their scroll containers"


def test_the_pin_backdrop_covers_the_column_gap():
    """⚠ The ``-8px`` in the CSS is ``panel_scroll.COL_GAP_PX``, written out.

    ``shell.py`` is a leaf module (see ``test_the_shell_stays_a_leaf_module``),
    so the literal cannot follow that constant by importing it — and a backdrop
    one gap too narrow leaves an 8px strip of moving digits beside the pinned
    column, which is exactly the see-through this design is here to remove.
    This is the check that keeps the two in step instead."""
    import re

    from pages.panel_scroll import COL_GAP_PX
    margins = re.findall(r"margin-right:\s*(-?\d+)px", shell.PANEL_SCROLL_CSS)
    assert margins == [str(-COL_GAP_PX)], (
        f"the pin backdrop reaches {margins} into the gap, not "
        f"{-COL_GAP_PX}px")


def test_the_pinned_cell_and_its_backdrop_share_one_grid_cell():
    """⚠ BOTH need ``grid-area: 1 / 1``, and the second one is the non-obvious
    half. A definitely-placed ``::after`` OCCUPIES that cell, so auto-placement
    moves every real cell one column right and wraps the last to a second row —
    measured, a dealer row grew 57px to 73px with the labels one column out of
    step with their numbers. Placing the first child explicitly puts it back."""
    rules = [r for r in _rules_only(shell.PANEL_SCROLL_CSS).split("}")
             if "{" in r]
    placed = [r for r in rules if "grid-area: 1 / 1" in r]
    assert len(placed) == 2, f"only {len(placed)} rule(s) place a grid cell"
    selectors = [r.split("{")[0].strip() for r in placed]
    assert ".ns-panel-row > :first-child" in selectors, selectors
    assert any(s.endswith("::after") for s in selectors), selectors


def test_a_two_cell_pin_gets_a_two_cell_backdrop():
    """Three of the four Desk panels do not lead with the column that names the
    row, so they pin their first TWO cells (see ``desk._PIN_DEPTHS``). The cell
    itself is transparent by design — the ``::after`` is what paints under it —
    so a two-cell pin over the one-cell backdrop would leave the scrolling
    numbers visible straight through the pinned symbol.

    The page cannot reach a pseudo-element, so the depth CLASS is the whole
    conversation between the two halves; this pins the stylesheet's side of it.
    ⚠ ``grid-column`` and not ``grid-area``: the base rule's ``grid-area: 1 / 1``
    already sets the row, and restating it here would break the neighbouring
    "exactly two rules place a grid cell" count."""
    decls = _declarations(shell.PANEL_SCROLL_CSS)
    wide = decls[".ns-panel-row.ns-pin-2::after"]
    assert "grid-column: 1 / 3" in wide, wide
    # ⚠ it must NOT restate the gap reach: one ``margin-right`` in the whole
    # sheet is what ``test_the_pin_backdrop_covers_the_column_gap`` reads.
    assert "margin-right" not in wide, wide


def test_the_pin_backdrop_is_the_panel_ground_and_its_hover_the_same_wash():
    """The backdrop hides the cells scrolling under the pinned column, so it has
    to BE the panel's ground - visibly, not approximately.

    It used to be two SAMPLED hexes (#0c131a and #121920), because the Desk's
    panels were the console's 160deg gradient card and no flat colour matched at
    every row. The 2026-09-19 consistency standard put them on ``theme.CARD``, a
    flat ground, and the console's gradient card was deleted with the rest of
    that vocabulary - so a sampled literal would now be a near-black patch
    inside a navy card, and it could never follow a theme edit either.

    The hover half is the non-obvious one: without it the pinned column stays
    dark while the rest of the row lights, which reads as the pin not belonging
    to the row. It is the SAME 6% wash ``desk._HOVER`` applies, computed over
    the ground rather than eyeballed against it."""
    import shell
    from pages.options import theme
    p = theme.THEME["palette"]
    decls = _declarations(shell.PANEL_SCROLL_CSS)
    backdrop = next(d for s, d in decls.items() if s.endswith(".ns-panel-row::after"))
    hover = decls[".ns-panel-row.cursor-pointer:hover::after"]
    assert f"background: {p['card_bg']}" in backdrop, backdrop
    assert f"background: {shell._wash(p['card_bg'], p['muted'], 0.06)}" in hover, hover
    # The hover really is a LIFT, not a repeat of the ground.
    assert shell._PIN_HOVER != shell._PIN_BG
    # And it must stay opaque: an 8-digit hex would let the moving digits through.
    for rule in (backdrop, hover):
        assert not re.search(r"#[0-9a-fA-F]{8}", rule), rule


def test_table_and_subtab_chrome_follow_the_theme():
    import shell
    from pages.options import theme
    p = theme.THEME["palette"]
    assert f"background: {p['input_bg']};" in shell.TABLE_CSS
    assert f"color: {p['icon']};" in shell.TABLE_CSS
    assert "text-transform: uppercase" not in shell.TABLE_CSS   # sentence-case headers
    assert f"background: {p['card_bg']};" in shell.SUBTAB_CSS
    assert f"color: {p['muted']};" in shell.SUBTAB_CSS


def test_both_entrypoints_paint_the_app_surface_and_fields():
    """⚠ BOTH, or the public and private screens drift - the published pages
    render the same modules."""
    webgui = pathlib.Path(__file__).resolve().parents[1]
    for path, func in ((webgui / "main.py", "_layout"),
                       (webgui / "live_main.py", "_render")):
        injected = _add_css_args(path, func)
        assert "SURFACE_CSS" in injected, f"{path.name} lost the app surface"
        assert "APP_FIELD_CSS" in injected, f"{path.name} lost the app-wide fields"
        # APP_FIELD_CSS's generic .q-tab rules tie with .compact-subtabs' on
        # specificity; the subtab row must be injected LATER so it wins.
        assert injected.index("APP_FIELD_CSS") < injected.index("SUBTAB_CSS"), path.name
        assert "ui.colors(**theme.QUASAR_COLORS)" in path.read_text(encoding="utf-8")


def test_both_content_columns_carry_the_app_scope():
    webgui = pathlib.Path(__file__).resolve().parents[1]
    assert 'classes("ns-app w-full p-4 gap-3 pb-10")' in \
        (webgui / "main.py").read_text(encoding="utf-8")
    # pb-10 on both: each origin mounts the fixed market-summary marquee, and
    # the padding is what keeps it off the last content row. Since 2026-12-04
    # the public column is the app's own, character for character: both wear
    # the one frame, and neither takes NiceGUI's page padding away any more
    # (the public origin once did, so its site menu could run edge to edge,
    # and padded its column p-8 / pb-14 to make up the difference).
    live = (webgui / "live_main.py").read_text(encoding="utf-8")
    assert '_CONTENT = "ns-app w-full p-4 gap-3 pb-10"' in live
    assert "nicegui-content" not in live


# --- the frame: the second seam (docs/plans/2026-12-04-one-site-plan.md) ----

# What ``frame.py`` may import beyond the stdlib, as full module names. CLOSED,
# like the shell's list above: an addition is a decision, and ``main``,
# ``bus_client``, ``app_settings``, ``auth*``, ``login_page``, ``alerts``,
# ``proxy`` or a page module appearing here would mean the public process had
# started loading the owner's code.
_FRAME_IMPORTS = {
    "nicegui.ui", "shell", "page_help", "market_hours", "frame_geometry", "repo_paths",
    "pages.session_clock", "pages.options.theme", "pages.ui_guard",
    "shared.market_calendar",
    "screen_names",   # every screen's one name (audit UI-01): pure data, no imports
    # The pill's next time (2026-12-06): the one clock format. Already loaded
    # through pages.session_clock, so it costs the public process nothing.
    "pages.fmt",
    # The page tours (2026-12-20): pure data plus hashlib/urllib, no bus, no
    # settings, no network (tests/test_tours.py pins its import list).
    "tours",
}


def _frame_imports() -> set[str]:
    import importlib.util
    import sys
    src = pathlib.Path(__file__).resolve().parents[1] / "frame.py"
    names = set()
    for node in ast.walk(ast.parse(src.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            for a in node.names:
                full = f"{node.module}.{a.name}"
                try:
                    is_mod = importlib.util.find_spec(full) is not None
                except ModuleNotFoundError:
                    is_mod = False
                names.add(full if is_mod else node.module)
    return {n for n in names if n.split(".")[0] not in sys.stdlib_module_names}


def test_frame_imports_only_its_closed_list():
    assert _frame_imports() == _FRAME_IMPORTS


_FRAME_PROBE = r"""
import sys
sys.path.insert(0, r"%s")
sys.path.insert(0, r"%s")
import frame
print("LOADED:" + ",".join(sorted(sys.modules)))
"""


def test_frame_never_imports_main_transitively():
    """A fresh interpreter, so a module an earlier test loaded cannot hide a
    transitive import: what ``import frame`` loads is what the public process
    pays, and none of the owner's modules may be in it."""
    import subprocess
    import sys
    webgui = pathlib.Path(__file__).resolve().parents[1]
    probe = _FRAME_PROBE % (webgui.parent, webgui)
    r = subprocess.run([sys.executable, "-c", probe], cwd=webgui,
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    line = r.stdout.strip().splitlines()[-1]
    assert line.startswith("LOADED:"), r.stdout
    loaded = set(line[len("LOADED:"):].split(","))
    forbidden = {"main", "bus_client", "app_settings", "auth", "auth_store",
                 "auth_middleware", "login_page", "alerts", "proxy"}
    assert not (loaded & forbidden), sorted(loaded & forbidden)
    assert not any(m.startswith("pages.options.scanner") for m in loaded)
