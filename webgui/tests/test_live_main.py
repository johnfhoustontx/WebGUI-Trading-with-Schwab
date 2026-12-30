"""The public live entrypoint — ``webgui/live_main.py``.

⚠ ORDERING TRAP. ``Client.page_routes`` is a NiceGUI GLOBAL. main.py and
live_main.py both register ``/desk`` and ``/sentiment``, so in one pytest
process the registry holds both sets and an absolute assertion would be
meaningless. Every route test here therefore imports ``main`` FIRST, so the
registry always holds both, and attributes each registration to the module that
DEFINED it -- see ``_live_builders``, which records why a before/after diff of
that registry is the wrong instrument here.

⚠ THESE TESTS MUTATE PROCESS-WIDE STATE, AND IMPORTING THE SUBJECT IS WHAT DOES
IT. ``live_main``'s module body calls ``bus_client.set_read_only(True)``,
``bus_client.set_url(...)`` and ``app_settings.freeze(...)`` — that IS the
entrypoint, and driving the tests from the entrypoint rather than from the
primitives is the whole point (CLAUDE.md's ``signal_band`` incident is the
standing example of a consumer-side assertion that passed for weeks against a
payload the producer never wrote). None of it can be undone by unimporting, so
these live in their own file behind a module-scoped teardown. Measured with that
teardown removed: 11 tests fail across four unrelated modules
(``test_settings``, ``test_options_simulator``, ``test_options_calculator_apply``,
``test_sentiment_bullbear``) -- the frozen store swallows their writes and the
read-only bus refuses their commands.

The ONE leak the teardown cannot reverse is the fourteen routes this import
adds to the shared ``nicegui.app`` — see ``test_auth_covers_every_route.py``,
which excludes them for exactly that reason.
"""
import ast
import inspect
import os
import pathlib
import subprocess
import sys

import pytest

import repo_paths

import app_settings
import bus_client

_LIVE_MAIN = pathlib.Path(__file__).resolve().parents[1] / "live_main.py"


def _child_env(**overrides):
    """Environment for a spawned probe, on a CENTRAL clock.

    ⚠ These probes run ``live_main`` OUTSIDE pytest, which is the entire point --
    only a fresh interpreter can see a TRANSITIVE ``import main``. But
    ``repo_paths.assert_central_time()`` is inert only under pytest (it keys on
    ``"pytest" in sys.modules``), so in the child it is LIVE, and on a host whose
    clock is not Central it raises before the probe prints anything. Every GitHub
    runner is UTC, so all three subprocess tests failed there while passing on a
    Central laptop -- which reads as a broken public entrypoint and is a wrong
    clock.

    Handing the child ``TZ`` gives it a genuinely Central clock rather than
    suppressing the guard. ⚠ An env escape ON the guard was considered and
    rejected: that is exactly the flag that ends up in a systemd unit and is
    never removed, and the guard exists because a wrong clock shifts every
    session window, roll date and expiry silently.

    ⚠ POSIX ONLY, AND SETTING IT ON WINDOWS IS ACTIVELY WRONG -- measured, not
    assumed. Windows has no tz database; its C runtime reads ``TZ`` as a POSIX
    ``STDoffset[DST]`` string, so ``America/Chicago`` does not fail loudly, it
    parses to a DIFFERENT ZONE: the child reported ``UTC+01:00`` and the guard
    refused on a machine whose clock was already Central. Hence the branch --
    on Windows the inherited OS zone is what the guard should see, and on a
    Central box that is exactly right.
    """
    env = dict(os.environ)
    if os.name == "posix":
        env["TZ"] = repo_paths.NAIVE_WALLCLOCK_TZ
    env.update(overrides)
    return env

# Control surfaces that must not exist in the public process. Mirrors (a subset
# of) tests/test_live_screens.FORBIDDEN — asserted again HERE because that file
# guards the table while this one guards what was actually registered.
FORBIDDEN_ROUTES = ("/terminate", "/settings", "/status", "/driver", "/manuals",
                    "/options/paper", "/options/captured", "/eod", "/logout")

# The one NON-PAGE route this process serves, and the only permitted addition to
# the fourteen. ``app.add_static_files("/static", ...)`` registers a single
# parameterised path; the header's brand mark is a file under it, so without the
# mount every published screen draws a broken-image icon. Named as a constant so
# the allowance in the route-set assertion below reads as a decision rather than
# as a set literal someone widened. See the two tests beneath that assertion.
ASSET_ROUTES = frozenset({"/static/{path:path}"})
# The Symbol Snapshot's board: the document the /ticker screen frames, the
# figures it polls and a company's logo. Three plain GET routes, registered by
# ``snapshot_routes``.
BOARD_ROUTES = frozenset({"/ticker/board", "/ticker/board/data",
                          "/ticker/logo"})
# The two addresses a finished Deep Dive and AI Query open at (``report_pages``).
REPORT_ROUTES = frozenset({"/ticker/deepdive", "/ticker/deepdive-query"})


@pytest.fixture(autouse=True, scope="module")
def _restore_process_state():
    """Undo everything importing the entrypoint installs, for the rest of the run."""
    yield
    import shell
    bus_client.set_read_only(False)
    bus_client.set_url(None)
    bus_client.reset()
    app_settings.unfreeze()
    app_settings.reset_cache()
    shell.unpublish()


def _live_builders():
    """``{route: page function}`` for the routes ``live_main`` registered.

    ⚠ NOT a before/after diff of the registry, for two measured reasons.
    ``Client.page_routes`` is ``{function: route}``, so a diff of route VALUES
    collapses ``/desk`` and ``/sentiment`` into the entries ``main`` already
    holds and reports them MISSING — that form agrees with the published table
    only when live_main has failed to register those two. And any diff at all is
    one-shot: ``import live_main`` runs the module body once, so the second test
    to ask sees no new registrations and an empty answer.

    Attribution by ``__module__`` is exact, order-independent, and says the thing
    the tests actually mean: this function was defined by the public entrypoint.
    ``main`` is imported first regardless, so the registry always holds both sets
    and no test can pass merely because the app's own routes were absent."""
    import main            # noqa: F401 -- imported FIRST, deliberately: see docstring
    import live_main       # noqa: F401 -- importing installs the refusals
    from nicegui import Client
    return {route: fn for fn, route in Client.page_routes.items()
            if getattr(fn, "__module__", "") == "live_main"}


def _live_routes():
    return set(_live_builders())


# --- the route set ----------------------------------------------------------

def test_it_registers_every_published_screen_and_nothing_else():
    import live_screens
    new = _live_routes()
    expected = {s.route for s in live_screens.SCREENS}
    assert new == expected, f"unexpected: {new - expected}; missing: {expected - new}"


def test_each_retired_route_redirects_permanently_to_its_target():
    """Called on the endpoint itself: in this suite the private app's auth gate
    is mounted on the SAME global app, so a request would meet the login first.
    The real process's route set is pinned by the subprocess test below."""
    import live_main    # noqa: F401 -- importing registers the redirects
    import live_screens
    from nicegui import app

    by_path = {getattr(r, "path", None): r for r in app.routes}
    for old, new in live_screens.RETIRED_ROUTES.items():
        route = by_path.get(old)
        assert route is not None, f"{old} is not registered"
        assert set(getattr(route, "methods", ())) >= {"GET"}
        resp = route.endpoint()
        assert resp.status_code == 308, old
        assert resp.headers["location"] == new, old


def test_it_registers_no_control_surface():
    """Non-vacuity for the test above: name the routes that would be a disaster.

    The set-equality assertion already covers this, but it fails as a diff of
    two sets and the reader has to work out which member matters. This one names
    the answer."""
    new = _live_routes()
    for route in FORBIDDEN_ROUTES:
        assert route not in new, f"the public process registered {route}"


# --- the guard that keeps /terminate off the public origin ------------------

def test_live_main_does_not_import_main():
    """THE GUARD.

    Source-level, because a behavioural test would pass in a process where main
    happened to be imported already — which is exactly the case in this suite."""
    tree = ast.parse(_LIVE_MAIN.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert not any(a.name == "main" for a in node.names), \
                "live_main imports main — that publishes /terminate and /settings"
        if isinstance(node, ast.ImportFrom):
            assert node.module != "main", \
                "live_main imports from main — that publishes /terminate and /settings"


def test_live_main_calls_none_of_the_sync_helpers():
    """``main``'s two ``sync_*`` helpers are cross-process WRITERS, not readers.

    Each reads ``app_settings.get(...)`` and then ``bus_client.request(...)``s the
    value to a Tier-2 service. Against a FROZEN store they would read the pinned
    default and re-assert it to the shared services — ``captured_autoclose_enabled``
    would re-arm auto-close on the paper book. (A third, ``sync_ticker_setting``,
    existed for the same reason until 2026-09-10, when the toggle it re-asserted
    stopped writing to any service at all.)

    Source-level and by NAME PREFIX, so a copy grown here "for symmetry" is
    caught as surely as a call. ``set_read_only`` would in fact refuse them; the
    refusal is the backstop, not the design."""
    tree = ast.parse(_LIVE_MAIN.read_text(encoding="utf-8"))
    called = [n.func.attr if isinstance(n.func, ast.Attribute) else n.func.id
              for n in ast.walk(tree)
              if isinstance(n, ast.Call)
              and isinstance(n.func, (ast.Attribute, ast.Name))]
    offenders = [name for name in called if name.startswith("sync_")]
    defined = [n.name for n in ast.walk(tree)
               if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
               and n.name.startswith("sync_")]
    assert offenders == [] and defined == [], (
        f"live_main must not call or define a sync_* helper: "
        f"called={offenders} defined={defined}")


def test_the_spawned_probes_carry_a_central_clock():
    """⚠ The three subprocess tests below are the ONLY ones that can see a
    transitive `import main`, and for two weeks they failed on every CI run for
    a reason that had nothing to do with imports: the child inherits the host's
    clock, every runner is UTC, and repo_paths refuses to start off Central.

    Pinned here rather than left implicit because the symptom lies -- the
    assertion that fires says "the public entrypoint did not import", which
    sends the next reader into live_main.py instead of at the clock.
    """
    if os.name == "posix":
        assert _child_env()["TZ"] == repo_paths.NAIVE_WALLCLOCK_TZ
    else:
        # ⚠ Windows reads TZ as a POSIX STDoffset string, so this exact value
        # parses to UTC+01:00 rather than Central -- setting it there BREAKS the
        # very guard it is meant to satisfy. Measured on this box.
        assert "TZ" not in _child_env() or _child_env()["TZ"] == os.environ.get("TZ")
    # An override must still win; _serve pops REDIS_LIVE_URL through this.
    assert _child_env(TZ="UTC")["TZ"] == "UTC"


def test_a_real_public_process_holds_no_route_of_the_apps():
    """THE PRODUCTION PROPERTY, in a process that looks like production.

    The two guards above are proxies: one says this file does not import
    ``main``, the other (``test_shell_seam``) says no page does. Neither can see
    a THIRD path -- a helper this module reaches that imports the app, today or
    later. In this suite that is unobservable, because every test process has
    already imported ``main`` for its own reasons.

    So run the entrypoint alone, the way the systemd unit does, and ask the
    interpreter. It enumerates the whole ASGI app, not just the page registry,
    so a raw ``@app.get`` reached transitively is caught as surely as a page. A
    pass means the fourteen routes really are all that exist on the public
    origin; a failure means ``/terminate`` is on the internet.
    """
    probe = (
        "import importlib.util, sys;"
        "spec = importlib.util.spec_from_file_location('live_main', sys.argv[1]);"
        "m = importlib.util.module_from_spec(spec); sys.modules['live_main'] = m;"
        "spec.loader.exec_module(m);"
        "from nicegui import app;"
        "print('main' in sys.modules);"
        "print(sorted(p for r in app.routes if (p := getattr(r, 'path', None))))"
    )
    out = subprocess.run([sys.executable, "-c", probe, str(_LIVE_MAIN)],
                         capture_output=True, text=True, timeout=180,
                         cwd=str(_LIVE_MAIN.parent.parent), env=_child_env())
    assert out.returncode == 0, f"the public entrypoint did not import: {out.stderr}"
    imported_main, routes = out.stdout.strip().splitlines()[-2:]
    assert imported_main == "False", (
        "importing live_main pulled main in transitively -- every @_page route, "
        "/terminate included, is now registered in the public process")

    import live_screens
    published = ({s.route for s in live_screens.SCREENS} | ASSET_ROUTES
                 | BOARD_ROUTES | REPORT_ROUTES | set(live_screens.RETIRED_ROUTES))
    # NiceGUI's own machinery (``/_nicegui/<ver>/...``, the websocket mount) is
    # the framework, not this app's surface. Everything else must be published.
    served = {p for p in ast.literal_eval(routes) if not p.startswith("/_nicegui")}
    assert served == published, (
        f"the public process serves {sorted(served - published)} beyond the "
        f"published screens; missing {sorted(published - served)}")


def test_the_static_mount_is_the_only_route_beyond_the_screens():
    """Non-vacuity for the allowance above: ``ASSET_ROUTES`` is a HOLE in the
    "fourteen routes and nothing else" assertion, so it is named here rather
    than left as a set literal a future edit could widen unremarked.

    ``/static`` is mounted because ``[brand].mark`` is a file under it and the
    header would otherwise draw a broken image (see
    ``test_the_brand_mark_resolves_on_this_origin``). ⚠ ``/voice`` is NOT
    mounted and must not be: those clips are synthesized on demand through
    ``edge_tts``, which is why ``PUBLIC_PINS`` switches voice off here at all."""
    assert ASSET_ROUTES == {"/static/{path:path}"}, ASSET_ROUTES


def test_the_board_routes_hang_off_the_one_symbol_screen():
    """Non-vacuity for ``BOARD_ROUTES``, the second allowance: the board lives
    under the screen that takes ``?symbol=`` and nowhere else, and it is the
    PUBLIC registration (the process gate, not the flag, hides a private alert;
    the flag is what a later private-only figure would key on)."""
    import live_main
    import live_screens
    (screen,) = [s for s in live_screens.SCREENS if s.symbol_param]
    assert BOARD_ROUTES == {f"{screen.route}/board", f"{screen.route}/board/data",
                            f"{screen.route}/logo"}
    source = inspect.getsource(live_main)
    assert 'snapshot_routes.register(nicegui_app, base=_symbol_screen.route, public=True)' \
        in source


def test_the_report_routes_are_the_ones_the_shell_resolves():
    import live_main
    import live_screens
    assert REPORT_ROUTES == set(live_screens.REPORT_ROUTES.values())
    assert "report_pages.register_public(nicegui_app, base=_symbol_screen.route)" \
        in inspect.getsource(live_main)
    assert "**live_screens.REPORT_ROUTES" in inspect.getsource(live_main)


def test_the_published_static_tree_holds_only_bundled_assets():
    """⚠ MOUNTING A DIRECTORY PUBLISHES EVERY FILE IN IT, including ones added
    later by someone thinking about the private app only.

    ``webgui/static`` is the alert WAVs and the brand images -- no config, no
    credentials, no data (``webgui/data`` is a different tree and is not
    mounted). This asserts the shape rather than a file list, so a new sound or
    a new logo passes and a ``.json``, ``.env``, ``.db`` or ``.py`` does not."""
    import shell

    # .woff2 / .css: the self-hosted fonts and their @font-face sheet (audit
    # UI-03). A licence text is allowed only as fonts/OFL-*.txt.
    allowed = {".wav", ".svg", ".png", ".jpg", ".jpeg", ".ico", ".webp",
               ".woff2", ".css"}

    def _ok(p):
        rel = p.relative_to(shell._STATIC_DIR).as_posix()
        if rel.startswith("fonts/OFL-") and p.suffix == ".txt":
            return True
        # The page tours (webgui/tours.py): the player, its manifest (the
        # narration text, already public on every page) and the recorded clips.
        # Named exactly, so the exception cannot widen into a general .js/.json.
        if rel in ("tour/tour.js", "tour/manifest.json"):
            return True
        if rel.startswith("tour/audio/") and p.suffix == ".mp3":
            return True
        return p.suffix.lower() in allowed

    offenders = [p.relative_to(shell._STATIC_DIR).as_posix()
                 for p in shell._STATIC_DIR.rglob("*")
                 if p.is_file() and not _ok(p)]
    assert offenders == [], (
        f"these files under webgui/static would be served unauthenticated on "
        f"live.neuralstrike.co: {offenders}")


# --- the read-only layers, driven from the ENTRYPOINT -----------------------

def test_it_puts_the_bus_in_read_only_mode_and_freezes_settings():
    """⚠ Driven by IMPORTING the entrypoint, not by calling the primitives.

    A consumer-side assertion never driven from the producer proves nothing."""
    import live_main       # noqa: F401 -- importing installs the refusals

    assert bus_client.is_read_only()
    assert app_settings.is_frozen()
    with pytest.raises(PermissionError):
        bus_client.request("options", {"type": "gamma_analyze"})


def test_it_declares_itself_the_public_origin_to_the_shell():
    """The layer a PAGE can act on.

    ``bus_client``'s refusal makes an enqueue impossible; it cannot make a
    button not be drawn, and a drawn one costs a full traceback in journald per
    anonymous click (``ui_guard.guard`` re-raises anything that is not the
    deleted-slot error). ``shell.publish()`` is what lets a page decline.

    ⚠ Driven from the ENTRYPOINT. A test calling ``shell.publish()`` itself
    would prove the pages read the flag and nothing about whether the live
    process ever sets it — the same consumer-side hole the ``signal_band``
    incident is the standing example of."""
    import live_main       # noqa: F401 -- importing installs the refusals
    import shell

    assert shell.is_public() is True
    assert shell.may_enqueue() is False


def test_the_frozen_settings_carry_every_screen_pin():
    import live_main       # noqa: F401
    import live_screens
    assert live_screens.SETTINGS_PINS, "no pins — this test would be vacuous"
    for key, value in live_screens.SETTINGS_PINS.items():
        assert app_settings.get(key) == value


def test_the_website_freezes_the_ticker_off():
    """``config/live_site.toml`` ships the website's ticker off (2026-12-05);
    driven by importing the entrypoint, so the frozen store is what the
    website really serves, not a hand-set value."""
    import live_main       # noqa: F401
    assert app_settings.get("ticker_enabled") is False


def test_the_website_freezes_how_the_gamma_page_opens():
    import live_main       # noqa: F401
    import live_site_config
    for key, value in live_site_config.gamma_pins().items():
        assert app_settings.get(key) == value, key


def test_a_frozen_store_refuses_a_write():
    """The pins have to be pins, not merely initial values: every published page
    still runs the REAL page module, and a page that writes a setting would
    otherwise persist a public visitor's choice into the owner's settings.json."""
    import live_main       # noqa: F401
    app_settings.set("macro_skin", "B")
    assert app_settings.get("macro_skin") == "A", \
        "app_settings.set() wrote through the freeze"


# --- the per-route binding, and what a visitor cannot reach -----------------

def test_each_route_renders_its_OWN_screen(monkeypatch):
    """THE LOOP-VARIABLE TRAP.

    A closure over the ``for`` variable makes all fourteen routes render the
    LAST screen — a bug that reads as "the site works" right up until you click
    a second tile, because the first one you open is usually the Desk and the
    last screen is a real page that renders fine. Every builder is driven here
    and the screen it asks for is recorded."""
    import live_main
    import live_screens

    seen = []
    monkeypatch.setattr(live_main, "_render", lambda s, **_k: seen.append(s))
    builders = _live_builders()
    for route in sorted(builders):
        builders[route]()

    assert [s.route for s in seen] == sorted(builders), \
        "a route rendered a screen that is not its own"
    assert len({id(s) for s in seen}) == len(live_screens.SCREENS), \
        "two routes share one Screen object — the loop variable leaked"


def test_no_published_route_takes_a_request_parameter():
    """⚠ A page-function parameter is a QUERY PARAMETER a stranger can set.

    Measured, not assumed: NiceGUI hands the page function's signature to
    FastAPI, so ``def _page(_s=screen)`` — the obvious per-iteration binding —
    makes ``_s`` settable, and ``GET /desk?_s=anything`` replaced the Screen with
    the string ``'anything'``. On this origin that reaches ``_render``, whose
    first act is ``importlib.import_module(f"pages.{screen.module}")``.

    The binding is done by ``_register``'s own parameter instead, which leaves
    the signature empty and nothing to inject."""
    import live_screens
    takes = {s.route for s in live_screens.SCREENS if s.symbol_param}
    for route, fn in sorted(_live_builders().items()):
        params = list(inspect.signature(fn).parameters)
        if route in takes:
            # The ONE deliberate parameter: a dossier's ticker, allow-listed by
            # pages.symbol.render through shared.symbols.clean_symbol.
            assert params == ["symbol"], (route, params)
            continue
        assert not params, (
            f"{route} takes {params} — a public query parameter. Bind the "
            "screen through _register's argument, not the page signature.")


# --- what a published page renders inside ------------------------------------


class _Slot:
    """A NiceGUI element stand-in that swallows the builder API."""

    def classes(self, *a, **k):
        return self

    def props(self, *a, **k):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _drive_render(screen, monkeypatch):
    """``_render`` one screen against a FAKE ``ui``; returns ``(css, head_html)``.

    A fake rather than the real thing because ``ui.add_css`` reaches the client
    as an ``addStyle("…")`` JavaScript call with the stylesheet re-escaped into
    a JS string literal -- so a real-``ui`` run cannot be asked whether a given
    block went in. What it CAN answer is what elements were built; that is
    ``_rendered`` below, and the two are used for the two different questions."""
    import types

    import live_main

    css: list = []
    head: list = []
    monkeypatch.setattr(live_main, "ui", types.SimpleNamespace(
        add_css=css.append, add_head_html=head.append,
        colors=lambda **_k: None,
        column=lambda *a, **k: _Slot(), row=lambda *a, **k: _Slot(),
        html=lambda *a, **k: _Slot(), label=lambda *a, **k: _Slot(),
        element=lambda *a, **k: _Slot(), query=lambda *a, **k: _Slot()))
    monkeypatch.setattr(live_main, "importlib", types.SimpleNamespace(
        import_module=lambda _n: types.SimpleNamespace(render=lambda **_k: None)))
    live_main._render(screen)
    return css, head


def _rendered(screen, monkeypatch):
    """Every element ``_render`` builds for ``screen``, with the PAGE stubbed.

    The page module is replaced -- fourteen real renders would be reading Redis
    -- but ``ui`` is the REAL one, so what the assertions below read is the
    element tree a visitor is served rather than a record of calls."""
    import types

    import live_main
    from nicegui import ui

    monkeypatch.setattr(live_main, "importlib", types.SimpleNamespace(
        import_module=lambda _n: types.SimpleNamespace(render=lambda **_k: None)))
    before = set(ui.context.client.elements)
    live_main._render(screen)
    return [e for key, e in ui.context.client.elements.items() if key not in before]


def _markup(elements):
    """The raw HTML every ``ui.html`` among ``elements`` carries."""
    return [str(getattr(e, "_props", {}).get("innerHTML", "")) for e in elements]


def test_the_public_render_injects_the_page_level_css(monkeypatch):
    """A published screen renders the REAL page module, so it needs the CSS that
    module's own widgets depend on -- sticky Deep Slate table headers
    (/opportunity, /flow) and the ``.compact-subtabs`` pill row (/net-premium-flow's
    group picker). Both used to be injected only by ``main._layout``, which this
    process may never import.

    Driven through ``_render`` rather than asserted as a substring of the file:
    a constant imported and never injected reads identically in the source."""
    import live_screens
    import shell

    board = next(s for s in live_screens.SCREENS if s.slug == "opportunity")
    seen, _head = _drive_render(board, monkeypatch)

    assert shell.TABLE_CSS in seen,         "the published tables render without their sticky headers"
    assert shell.SUBTAB_CSS in seen,         "the published subtab rows render as stock Quasar tabs"
    assert shell.PANEL_SCROLL_CSS in seen,   "the published /desk panels clip instead of scrolling"
    from pages.options import theme
    assert theme.SURFACE_CSS in seen,   "the published screens sit on Quasar's grey"
    assert theme.APP_FIELD_CSS in seen, "the published fields render as stock Quasar"


# --- the public frame: whose screen a stranger is looking at ----------------
# Since 2026-12-04 (docs/plans/2026-12-04-one-site-design.md) a published screen
# wears the APP'S OWN FRAME -- the rail, the header and the tab strip, from
# ``frame.py`` -- in its public mode: only this origin's pages, no account or
# System rows, the logo a link to the site's Home, and the site's own menu at
# the rail's foot. These pin that frame and the things it must never become.

@pytest.fixture
def _published():
    """The origin as this process declares it at import. Set here rather than
    trusted from the import, because another file's test may have unpublished
    the shell since, and the frame reads the route map at every build."""
    import live_screens
    import shell
    before = dict(shell._ORIGIN)
    shell.publish(live_screens.PUBLIC_ROUTES)
    yield
    shell._ORIGIN.clear()
    shell._ORIGIN.update(before)


def _crumb_leaves(elements):
    """The breadcrumb's leaf labels (the app's leaf style, with text)."""
    from nicegui import ui

    import shell
    want = set(shell._CRUMB_LEAF.split())
    return [e.text for e in elements
            if isinstance(e, ui.label) and e.text and want <= set(e.classes)]


def test_every_published_screen_carries_the_frame(monkeypatch, _published):
    """The app's frame, on every screen: a rail (``q-drawer``) and a header bar
    (``q-header``), built by ``frame.build`` -- one frame for both origins."""
    import live_screens
    from nicegui import ui

    for screen in live_screens.SCREENS:
        made = _rendered(screen, monkeypatch)
        assert [e for e in made if isinstance(e, ui.left_drawer)], \
            f"{screen.route} renders no rail"
        assert [e for e in made if isinstance(e, ui.header)], \
            f"{screen.route} renders no header"


def test_every_published_screen_carries_the_one_disclaimer(monkeypatch, _published):
    """Audit UI-17/22: 26 of 27 public screens said nothing about what they are.
    Each now ends with the site's own sentence, ``site_nav.DISCLAIMER``, once,
    after the page's content -- the same words as every site page's footer."""
    import live_screens
    from nicegui import ui

    from shared import site_nav

    for screen in live_screens.SCREENS:
        made = _rendered(screen, monkeypatch)
        said = [e for e in made if isinstance(e, ui.label)
                and getattr(e, "text", "") == site_nav.DISCLAIMER]
        assert len(said) == 1, f"{screen.route}: the disclaimer {len(said)} times"


def test_the_header_names_the_screen_it_is(monkeypatch, _published):
    """WHICH screen, as the app's breadcrumb leaf for the page it publishes.

    Checked both ways -- its own leaf is present AND no other screen's is --
    because the loop-variable trap this file already pins would show up here as
    every header reading the same page, which is a header worse than none."""
    import frame
    import live_screens

    leaf = {s.route: frame.breadcrumb_trail(s.private_route)[-1]
            for s in live_screens.SCREENS}
    for screen in live_screens.SCREENS:
        shown = _crumb_leaves(_rendered(screen, monkeypatch))
        assert shown == [leaf[screen.route]], f"{screen.route} reads {shown}"
        wrong = {v for v in leaf.values() if v != leaf[screen.route]} & set(shown)
        assert not wrong, f"{screen.route} names {wrong}"


def test_the_public_frame_links_only_to_this_origin_or_the_site(monkeypatch, _published):
    """⚠ Settings, Terminate, Sign out DO NOT EXIST in this process, and that
    origin separation IS the security control. So every address the frame
    carries, on EVERY screen, is a page this origin publishes or a page on the
    public site -- never a private route, never the app's host."""
    import re

    import live_screens

    site = f"https://{repo_paths.SITE_HOST}/"
    served = set(live_screens.PUBLIC_ROUTES.values())
    for screen in live_screens.SCREENS:
        elements = _rendered(screen, monkeypatch)
        targets = []
        for element in elements:
            props = getattr(element, "_props", {})
            for key in ("href", "to"):
                if isinstance(props.get(key), str):
                    targets.append(props[key])
        targets += re.findall(r'href="([^"]*)"', "".join(_markup(elements)))
        assert targets, f"{screen.route}: no links -- this would be vacuous"
        bad = [t for t in targets if t not in served and not t.startswith(site)]
        assert bad == [], f"{screen.route} links to {bad}"
        assert site in targets, f"{screen.route}: the logo does not go home"


def test_the_public_frame_carries_one_countdown(monkeypatch, _published):
    """The session countdown is the frame header's on both origins, exactly
    one. The Desk once drew its own here, where there was no header; that it
    no longer does is ``test_desk.test_the_public_desk_draws_no_countdown_of_its_own``
    (this render stubs the page, so it can only speak for the frame)."""
    import live_screens

    (desk,) = [s for s in live_screens.SCREENS if s.route == "/desk"]
    texts = [str(getattr(e, "text", "")) for e in _rendered(desk, monkeypatch)]
    assert len([t for t in texts if t in ("TO OPEN", "TO CLOSE")]) == 1, texts


def test_the_public_frame_builds_no_owner_rows(monkeypatch, _published):
    import live_screens

    for screen in live_screens.SCREENS:
        texts = {str(getattr(e, "text", "")) for e in _rendered(screen, monkeypatch)}
        for hidden in ("Portfolio", "More", "System Status", "Settings",
                       "Stop All Services", "Sign out", "ACCOUNT"):
            assert hidden not in texts, f"{screen.route} shows {hidden}"


def test_the_public_render_injects_the_frame_and_brand_css(monkeypatch, _published):
    """The frame's own stylesheet (the rail, the tab strip, the pill, the phone
    block) goes in FIRST, as ``main._layout`` injects it, and the wordmark's
    gradients with it -- without ``theme.BRAND_CSS`` the wordmark paints two
    TRANSPARENT words."""
    import frame
    import live_screens
    import shell
    from pages.options import theme

    css, head = _drive_render(live_screens.SCREENS[0], monkeypatch)
    assert css and css[0] == frame._NAV_CSS, "the frame's CSS must go in first"
    assert theme.BRAND_CSS, "the theme built no brand CSS -- this would be vacuous"
    assert theme.BRAND_CSS in css, "the wordmark renders transparent"
    if theme.BRAND_FONT_HEAD_HTML:
        assert theme.BRAND_FONT_HEAD_HTML in head, \
            "the wordmark renders in the body font"
    if theme.NAV_THEME_CSS:
        assert theme.NAV_THEME_CSS in css, "the configured [menu] look is lost"
    # And the frame did not displace what was already going in.
    assert shell.TABLE_CSS in css


def test_the_brand_mark_resolves_on_this_origin():
    """⚠ THE MOUNT, read from the page's side. ``[brand].mark`` is a URL under
    ``/static`` and this process serves its OWN ASGI app: measured on prod
    before the mount existed, ``:8500/static/img/neuralstrike-mark.svg`` was 200
    and ``:8501`` was 404 -- so every published header would have drawn a broken
    image while the markup read as entirely correct."""
    import shell

    mark = shell.brand_mark_src()
    assert mark.startswith("/static/"), mark
    assert (shell._STATIC_DIR / mark[len("/static/"):]).is_file()


# --- the entrypoint's own shape ---------------------------------------------

def test_it_binds_loopback_only():
    """Caddy terminates TLS for LIVE_HOST and is the only thing that should ever
    talk to this port — the same rule the private app follows, and for the same
    reason. ⚠ Never widen this to a wildcard bind.

    Read off the ``ui.run`` CALL rather than as a substring of the file: the
    first draft of this test grepped for the wildcard and failed on the comment
    warning against it, which is a test that cannot distinguish the rule from a
    note about the rule."""
    tree = ast.parse(_LIVE_MAIN.read_text(encoding="utf-8"))
    hosts = [kw.value.value
             for node in ast.walk(tree) if isinstance(node, ast.Call)
             and isinstance(node.func, ast.Attribute) and node.func.attr == "run"
             for kw in node.keywords
             if kw.arg == "host" and isinstance(kw.value, ast.Constant)]
    assert hosts == ["127.0.0.1"], f"ui.run binds {hosts}, not loopback only"


def test_it_serves_the_live_port_not_the_app_port():
    """A copy-paste of ``NICEGUI_PORT`` would put the public process on the
    private app's port, where it would silently fail to bind (the app already
    holds it) and the OLD server would keep serving — the documented
    failed-bind-is-silent trap."""
    import repo_paths
    src = _LIVE_MAIN.read_text(encoding="utf-8")
    assert "NICEGUI_LIVE_PORT" in src
    assert "NICEGUI_PORT" not in src.replace("NICEGUI_LIVE_PORT", "")
    assert repo_paths.NICEGUI_LIVE_PORT != repo_paths.NICEGUI_PORT


# --- what a published PAGE must not do --------------------------------------
# ⚠ Driven by importing the entrypoint, so the real ``PUBLIC_PINS`` are what
# switch the feature off. A hand-set ``voice_enabled=False`` would pass just as
# happily against a table that had never pinned it.

def _desk_elements():
    """``render()``'s newly built elements, in build order."""
    from nicegui import ui
    from pages import desk

    before = set(ui.context.client.elements)
    desk.render()
    return [e for key, e in ui.context.client.elements.items() if key not in before]


def _unlock_buttons(elements):
    from pages import desk
    return [e for e in elements
            if str(getattr(e, "text", "")) == desk.VOICE_UNLOCK_LABEL]


def test_the_published_desk_builds_no_voice_unlock_button():
    """FINDING 1. ``voice_enabled`` is pinned False because ``webgui/voice.py``
    synthesizes through ``edge_tts`` — a network call to a Microsoft endpoint —
    and writes an mp3 this process does not even mount ``/voice`` to serve.

    The pin covered ``speak_phrases`` and ``_prewarm_clips`` and MISSED the
    third caller: ``_unlock_voice``, reachable from a browser console in two
    messages (``emitEvent('desk_voice_blocked')`` reveals the button, then a
    click). A control that cannot work must not be drawn."""
    import live_main       # noqa: F401 -- importing installs the pins
    assert _unlock_buttons(_desk_elements()) == []


def test_the_unlock_handler_refuses_even_if_the_button_is_reached(monkeypatch):
    """The other half: the handler refuses underneath.

    Not drawing the button is unreachable-by-construction only for as long as
    nothing else reveals it, and ``ui.on(VOICE_BLOCKED_EVENT, ...)`` is
    registered on the client LAYOUT — which is visible, so NiceGUI's
    hidden-element event gate does not apply. So the handler is captured from a
    render where voice is ON, and then driven with the origin's own pins.

    ``app_settings.load`` is monkeypatched rather than the store unfrozen: the
    freeze is installed by ``import live_main``, and a module already in
    ``sys.modules`` does not reinstall it, so an unfreeze here would disarm
    every other test in this file depending on the order they ran in."""
    import asyncio

    import app_settings
    import live_screens
    from pages import desk

    calls = []
    monkeypatch.setattr(desk._voice, "ensure",
                        lambda *a, **k: calls.append(a) or None)
    monkeypatch.setattr(desk._voice, "prewarm", lambda *a, **k: None)

    monkeypatch.setattr(app_settings, "load", lambda: {"voice_enabled": True})
    buttons = _unlock_buttons(_desk_elements())
    assert len(buttons) == 1, "voice on: the unlock button must still be built"
    # ⚠ NOT ``listener.handler``. ``Button.on_click`` registers a one-argument
    # lambda that hands the real callback to NiceGUI's ``handle_event``, which
    # SCHEDULES a coroutine on the running loop and returns None — so calling
    # the listener in a test runs nothing at all and every assertion after it
    # is vacuous. Measured: with the guard deleted, the version of this test
    # that drove ``listener.handler`` still passed. The page's own callback is
    # the first free variable of that lambda.
    wrapper = next(listener.handler
                   for listener in buttons[0]._event_listeners.values()
                   if listener.type == "click")
    names = wrapper.__code__.co_freevars
    handler = wrapper.__closure__[names.index("callback")].cell_contents
    assert handler.__name__ == "_unlock_voice", handler

    async def _no_thread(fn, *a, **k):
        return fn(*a, **k)

    monkeypatch.setattr(desk.run, "io_bound", _no_thread)
    # Now the origin's own pin, exactly as ``live_main`` applies it.
    monkeypatch.setattr(app_settings, "load",
                        lambda: dict(live_screens.SETTINGS_PINS))
    asyncio.run(handler())
    assert calls == [], "the unlock handler synthesized with voice pinned off"

    # Non-vacuity: the very same call DOES synthesize once voice is on again.
    monkeypatch.setattr(app_settings, "load", lambda: {"voice_enabled": True})
    asyncio.run(handler())
    assert calls, "the test never reached the synthesizer at all"


# --- layer 1: the read-only Redis ACL credential ----------------------------
# ⚠ The layer that can be ABSENT while everything looks correct. Unset, the Bus
# falls back to MEMURAI_URL -- the same full read/write credential every service
# holds -- and no page, badge or health probe says so. These tests exist because
# a control that reads as configured and does not exist is this repo's most
# expensive recurring shape.

def _live_main():
    import live_main
    return live_main


def test_a_missing_acl_credential_warns_and_names_the_consequence(caplog):
    """WARNING, not silence. The old code's only trace of this was a comment
    claiming "prod's unit always sets it" -- which was false: the unit loads a
    FILE, and a forgotten line lands here with nothing said."""
    live_main = _live_main()
    with caplog.at_level("WARNING", logger="webgui.live"):
        assert live_main.resolve_acl_url({}) is None
    text = caplog.text
    assert live_main.ACL_URL_VAR in text
    assert "read/write" in text, "the warning must name what is lost, not just the variable"


def test_an_empty_or_blank_credential_counts_as_missing(caplog):
    """`REDIS_LIVE_URL=` in an env file is a PRESENT variable with an empty
    value, and systemd passes it through. So is a line with a stray space."""
    live_main = _live_main()
    with caplog.at_level("WARNING", logger="webgui.live"):
        assert live_main.resolve_acl_url({live_main.ACL_URL_VAR: ""}) is None
        assert live_main.resolve_acl_url({live_main.ACL_URL_VAR: "   "}) is None
    assert caplog.text.count(live_main.ACL_URL_VAR) >= 2


def test_a_present_credential_is_used_verbatim_and_says_nothing(caplog):
    live_main = _live_main()
    import repo_paths
    url = f"redis://live:pw@127.0.0.1:6379/{repo_paths.REDIS_DB}"
    with caplog.at_level("WARNING", logger="webgui.live"):
        assert live_main.resolve_acl_url({live_main.ACL_URL_VAR: url}) == url
    assert caplog.text == "", f"a correct credential must be quiet: {caplog.text!r}"


def test_a_credential_pointing_at_another_environments_db_warns(caplog):
    """``REDIS_LIVE_URL`` carries the DB INDEX in its path, so it BYPASSES
    ``repo_paths.REDIS_DB`` -- the one value that keeps dev off prod's data. A
    URL copied from prod's env file into dev's aims dev's public process at prod
    db 0, and every screen then renders prod's real book while looking like dev."""
    live_main = _live_main()
    import repo_paths
    other = 1 if repo_paths.REDIS_DB == 0 else 0
    url = f"redis://live:pw@127.0.0.1:6379/{other}"
    with caplog.at_level("WARNING", logger="webgui.live"):
        assert live_main.resolve_acl_url({live_main.ACL_URL_VAR: url}) == url
    assert str(other) in caplog.text and str(repo_paths.REDIS_DB) in caplog.text


def test_a_url_naming_no_db_is_not_reported_as_a_mismatch(caplog):
    """"Unstated" and "explicitly the wrong db" are different claims. Warning on
    the first would train the operator to ignore the second."""
    live_main = _live_main()
    with caplog.at_level("WARNING", logger="webgui.live"):
        live_main.resolve_acl_url({live_main.ACL_URL_VAR: "redis://live:pw@127.0.0.1:6379"})
    assert caplog.text == ""


def test_prod_refuses_to_serve_without_the_credential():
    live_main = _live_main()
    with pytest.raises(SystemExit) as exc:
        live_main.require_acl_url(None, env_name="prod")
    assert live_main.ACL_URL_VAR in str(exc.value)
    assert ".env.live" in str(exc.value), "the message must say where to put it"


def test_dev_is_allowed_to_serve_without_the_credential(caplog):
    """Dev's live origin is not fronted by the edge at all -- the Caddyfile
    generator refuses to run outside prod -- so there is no public exposure to
    protect, and refusing would block the standing "verify running in dev" rule."""
    live_main = _live_main()
    with caplog.at_level("WARNING", logger="webgui.live"):
        assert live_main.require_acl_url(None, env_name="dev") is None
    assert live_main.ACL_URL_VAR in caplog.text


def test_a_credential_is_accepted_without_comment(caplog):
    live_main = _live_main()
    with caplog.at_level("WARNING", logger="webgui.live"):
        assert live_main.require_acl_url("redis://live:pw@h:6379/0", env_name="prod") is None
    assert caplog.text == ""


def test_the_refusal_runs_before_the_server_starts():
    """⚠ The ORDERING is the point. A check that runs after ``ui.run`` has
    already served the first anonymous request holding the write credential.

    Read off the ``__main__`` block's statement list rather than as a substring,
    so a mention in a comment cannot satisfy it -- the same instrument
    ``test_it_binds_loopback_only`` uses, for the same reason."""
    tree = ast.parse(_LIVE_MAIN.read_text(encoding="utf-8"))
    guards = [n for n in tree.body if isinstance(n, ast.If)]
    assert guards, "no __main__ guard in the entrypoint"
    calls = [n.func.attr if isinstance(n.func, ast.Attribute) else n.func.id
             for g in guards for n in ast.walk(g) if isinstance(n, ast.Call)
             and isinstance(n.func, (ast.Name, ast.Attribute))]
    assert "require_acl_url" in calls, \
        "the __main__ block does not call the refusal at all"
    assert calls.index("require_acl_url") < calls.index("run"), \
        "the credential is checked AFTER ui.run -- the server is already public"


# --- the same property, driven from a real process --------------------------
# ⚠ The three tests above call the primitives. This one runs the entrypoint the
# way the unit does. A consumer-side assertion never driven from the producer
# proves nothing -- CLAUDE.md's ``signal_band`` incident is the standing example.

# The child also needs a Redis to ask "can this credential write?" (SE-04), and
# the box running the suite has none. ``LIVE_TEST_REDIS`` stands one in at the
# client class: ``deny`` refuses every write the way an ACL user does, ``allow``
# accepts them the way the admin user would. Unset, the real client is used and
# nothing answers.
_SERVE_PROBE = (
    "import os, runpy, sys, nicegui.ui, redis;"
    "nicegui.ui.run = lambda *a, **k: print('SERVED');"
    "mode = os.environ.get('LIVE_TEST_REDIS');\n"
    "def _write(self, *a, **k):\n"
    "    if mode == 'deny':\n"
    "        raise redis.exceptions.NoPermissionError('NOPERM')\n"
    "    return 1\n"
    "if mode:\n"
    "    redis.Redis.set = _write; redis.Redis.xadd = _write; redis.Redis.delete = _write\n"
    "runpy.run_path(sys.argv[1], run_name='__main__')"
)


def _serve(acl_url, redis_mode="deny"):
    """Run ``live_main.py`` as ``__main__`` with ``ui.run`` stubbed out."""
    env = _child_env()
    env.pop("REDIS_LIVE_URL", None)
    env["LIVE_TEST_REDIS"] = redis_mode
    # The child must NOT present as pytest: repo_paths keys that off
    # ``"pytest" in sys.modules``, and under it ENV_NAME is pinned to prod
    # regardless of the marker -- which is what makes the dev branch reachable.
    env.pop("PYTEST_CURRENT_TEST", None)
    if acl_url is not None:
        env["REDIS_LIVE_URL"] = acl_url
    return subprocess.run([sys.executable, "-c", _SERVE_PROBE, str(_LIVE_MAIN)],
                          capture_output=True, text=True, timeout=180,
                          cwd=str(_LIVE_MAIN.parent.parent), env=env)


def test_a_real_prod_process_will_not_serve_without_the_acl_user():
    """THE PRODUCTION PROPERTY. ``REDIS_LIVE_URL`` unset, in a process that
    looks like the systemd unit's: it must never reach ``ui.run``."""
    out = _serve(None)
    assert out.returncode != 0, (
        f"the public entrypoint SERVED with no ACL credential: {out.stdout!r}")
    assert "SERVED" not in out.stdout
    assert "REDIS_LIVE_URL" in out.stderr, out.stderr


def test_a_real_prod_process_serves_once_the_acl_user_is_given():
    """Non-vacuity partner: the refusal must be about the credential and not
    about anything else the entrypoint does on its way to ``ui.run``."""
    import repo_paths
    out = _serve(f"redis://live:pw@127.0.0.1:6379/{repo_paths.REDIS_DB}")
    assert out.returncode == 0, out.stderr
    assert "SERVED" in out.stdout, out.stdout


def test_a_real_prod_process_will_not_serve_with_a_credential_that_can_write():
    """SE-04, from the entrypoint: the URL names a user and looks right, and
    the server lets that user write. It must never reach ``ui.run``."""
    import repo_paths
    out = _serve(f"redis://live:pw@127.0.0.1:6379/{repo_paths.REDIS_DB}",
                 redis_mode="allow")
    assert out.returncode != 0, f"served with a write credential: {out.stdout!r}"
    assert "SERVED" not in out.stdout
    assert "WRITE" in out.stderr, out.stderr


def test_a_real_prod_process_will_not_serve_as_the_default_user():
    import repo_paths
    out = _serve(f"redis://127.0.0.1:6379/{repo_paths.REDIS_DB}")
    assert out.returncode != 0 and "SERVED" not in out.stdout
    assert "default" in out.stderr.lower(), out.stderr



# ── the disconnect-race log filter ──────────────────────────────────────────

def test_a_real_public_process_filters_the_disconnect_race():
    """The public screens drop NiceGUI's benign "parent slot of the element has
    been deleted" record, as the private app does.

    It is a timer meeting a disconnect (CLAUDE.md, ``ui_guard``), and this is the
    process with the MOST disconnects - every anonymous visitor closing a tab -
    so without the filter its journal is the noisiest place that traceback
    appears. ``main.py`` installs it; this is a separate entrypoint and has to
    install it itself.

    ⚠ A FRESH interpreter, for the reason the route test above gives: main.py
    installs this filter at MODULE level, and every test process has imported
    main for its own reasons - so in-process the filter is already on the logger
    and this would pass whether live_main installed it or not. The probe also
    reports whether ``main`` was imported, because if it had been, main could be
    the one that installed it.
    """
    probe = (
        "import importlib.util, logging, sys;"
        "spec = importlib.util.spec_from_file_location('live_main', sys.argv[1]);"
        "m = importlib.util.module_from_spec(spec); sys.modules['live_main'] = m;"
        "spec.loader.exec_module(m);"
        "print('main' in sys.modules);"
        "print(sorted(type(f).__name__ for f in logging.getLogger('nicegui').filters))"
    )
    out = subprocess.run([sys.executable, "-c", probe, str(_LIVE_MAIN)],
                         capture_output=True, text=True, timeout=180,
                         cwd=str(_LIVE_MAIN.parent.parent), env=_child_env())
    assert out.returncode == 0, f"the public entrypoint did not import: {out.stderr}"
    imported_main, filters = out.stdout.strip().splitlines()[-2:]
    assert imported_main == "False", "main was imported, so it could have installed it"
    assert "_DeletedSlotFilter" in ast.literal_eval(filters), (
        "the public process does not filter the disconnect race - every visitor "
        "closing a tab can write a full traceback to its journal")


def test_the_filter_is_installed_after_every_refusal():
    """The filter touches no page, but nothing from ``pages`` belongs above the
    read-only layers - this file's docstring is explicit that the import order
    is load-bearing, and warns against tidying it into one block at the top.

    ⚠ Compared by AST statement line, NOT by text position: the module docstring
    names ``app_settings.freeze(...)`` on its own, far above any code, so a
    ``src.index(...)`` comparison would pass no matter where the install went.
    """
    tree = ast.parse(_LIVE_MAIN.read_text(encoding="utf-8"))

    def _call_line(dotted):
        for node in tree.body:
            if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
                f = node.value.func
                name = (f"{f.value.id}.{f.attr}"
                        if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name)
                        else getattr(f, "id", None))
                if name == dotted:
                    return node.lineno
        return None

    imports = [n.lineno for n in tree.body
               if isinstance(n, ast.ImportFrom) and n.module == "pages.ui_guard"]
    freeze = _call_line("app_settings.freeze")
    publish = _call_line("shell.publish")
    install = _call_line("install_deleted_slot_log_filter")
    assert freeze and publish, "the read-only layers moved - re-read this test"
    assert imports, "live_main never imports the filter"
    assert install, "live_main never installs the filter"
    last_layer = max(freeze, publish)
    assert min(imports) > last_layer and install > last_layer, (
        "the filter arrives before the read-only layers are in place")


# --- SE-04: the credential must be a named user, and must not be able to write ---
# ``REDIS_LIVE_URL`` being SET proved nothing about what it could do. A URL with
# no user is the DEFAULT user, and the Bus then authenticated it with the admin
# password from the environment: the read-only layer was absent while the
# startup check passed.

@pytest.mark.parametrize("url", [
    "redis://127.0.0.1:6379/0",                 # no user at all
    "redis://:adminpw@127.0.0.1:6379/0",        # a password for the default user
    "redis://default:adminpw@127.0.0.1:6379/0",
    "redis://DEFAULT:adminpw@127.0.0.1:6379/0",
])
def test_prod_refuses_a_url_that_is_the_default_user(url):
    live_main = _live_main()
    with pytest.raises(SystemExit) as exc:
        live_main.require_acl_url(url, env_name="prod")
    assert "default" in str(exc.value).lower()


def test_dev_only_warns_about_a_default_user(caplog):
    live_main = _live_main()
    with caplog.at_level("WARNING", logger="webgui.live"):
        assert live_main.require_acl_url("redis://127.0.0.1:6379/1", env_name="dev") is None
    assert "default" in caplog.text.lower()


class _Denied(Exception):
    pass


class _FakeRedis:
    """Stands in for the raw client: ``writes`` lists what was allowed."""

    def __init__(self, allow=(), unreachable=False):
        self.allow, self.unreachable, self.writes = set(allow), unreachable, []

    def _try(self, op, key):
        if self.unreachable:
            raise ConnectionError("no route to redis")
        if op in self.allow:
            self.writes.append((op, key))
            return True
        import redis
        raise redis.exceptions.NoPermissionError("NOPERM")

    def set(self, key, value, ex=None):
        return self._try("set", key)

    def xadd(self, key, fields, maxlen=None):
        return self._try("xadd", key)

    def delete(self, *keys):
        self.writes.append(("delete", keys))
        return 1


def test_a_credential_that_is_denied_every_write_passes():
    live_main = _live_main()
    assert live_main.write_probe(_FakeRedis()) == "denied"


@pytest.mark.parametrize("allow", [{"set"}, {"xadd"}, {"set", "xadd"}])
def test_a_credential_that_can_write_is_caught(allow):
    live_main = _live_main()
    client = _FakeRedis(allow=allow)
    assert live_main.write_probe(client) == "allowed"
    assert any(op == "delete" for op, _ in client.writes), "the probe key was left behind"


def test_the_probe_writes_where_it_matters():
    """A cache key and a command stream: the two things a write credential
    could damage. A key outside both would be denied by the key pattern alone
    and prove nothing about the commands."""
    live_main = _live_main()
    client = _FakeRedis(allow={"set", "xadd"})
    live_main.write_probe(client)
    keys = [k for op, k in client.writes if op in ("set", "xadd")]
    assert any(k.startswith("cache:") for k in keys)
    assert any(k.startswith("cmd:") for k in keys)


def test_an_unreachable_redis_is_not_a_pass():
    live_main = _live_main()
    assert live_main.write_probe(_FakeRedis(unreachable=True)) == "unreachable"


def test_prod_refuses_to_serve_with_a_credential_that_can_write():
    live_main = _live_main()
    with pytest.raises(SystemExit) as exc:
        live_main.require_read_only(lambda: "allowed", env_name="prod")
    assert "WRITE" in str(exc.value)


def test_prod_refuses_when_it_cannot_check(monkeypatch):
    live_main = _live_main()
    monkeypatch.setattr(live_main.time, "sleep", lambda s: None)
    calls = []

    def probe():
        calls.append(1)
        return "unreachable"

    with pytest.raises(SystemExit):
        live_main.require_read_only(probe, env_name="prod")
    assert len(calls) > 1, "one failed connection must be retried before refusing"


def test_prod_serves_once_the_write_is_denied(monkeypatch):
    live_main = _live_main()
    monkeypatch.setattr(live_main.time, "sleep", lambda s: None)
    answers = iter(["unreachable", "denied"])
    assert live_main.require_read_only(lambda: next(answers), env_name="prod") is None


def test_dev_warns_and_serves_whatever_the_probe_says(caplog):
    live_main = _live_main()
    with caplog.at_level("WARNING", logger="webgui.live"):
        assert live_main.require_read_only(lambda: "allowed", env_name="dev") is None
    assert "write" in caplog.text.lower()


def test_the_write_check_also_runs_before_the_server_starts():
    tree = ast.parse(_LIVE_MAIN.read_text(encoding="utf-8"))
    guards = [n for n in tree.body if isinstance(n, ast.If)]
    calls = [n.func.attr if isinstance(n.func, ast.Attribute) else n.func.id
             for g in guards for n in ast.walk(g) if isinstance(n, ast.Call)
             and isinstance(n.func, (ast.Name, ast.Attribute))]
    assert "require_read_only" in calls
    assert calls.index("require_read_only") < calls.index("run")



def test_the_dossier_route_hands_its_ticker_to_the_page(monkeypatch):
    import live_main
    seen = []
    monkeypatch.setattr(live_main, "_render",
                        lambda s, **k: seen.append((s.slug, k)))
    _live_builders()["/ticker"](symbol="mu")
    _live_builders()["/opening-scalp"]()
    assert seen == [("symbol", {"symbol": "mu"}), ("opening-scalp", {})]


# --- audit SE-09: the stack's secrets are not this process's to read ----------

def test_a_readable_stack_env_is_warned_about(tmp_path):
    import live_main
    env = tmp_path / ".env"
    env.write_text("PROXY_SHARED_SECRET=x\n")
    said = live_main.isolation_warning(env)
    assert said and "SE-09" in said and str(env) in said


def test_an_unreadable_or_absent_env_says_nothing(tmp_path):
    import live_main
    assert live_main.isolation_warning(tmp_path / "missing.env") is None
