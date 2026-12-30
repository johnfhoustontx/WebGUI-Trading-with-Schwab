"""Render ONE page module on a local NiceGUI server, with the app's page CSS.

For checking a page in a real browser without the login or a dev stack (there
is no dev environment - CLAUDE.md "Environments"). A fake Bus stands in for
Redis; ``--seed file.json`` fills it with ``{view: payload}`` first. The page
is drawn in the same ``ns-app`` content column, with the same CSS, that both
entrypoints give it - with no nav rail or header unless ``--frame ROUTE`` asks
for the app's frame (``webgui/frame.py``) around it, built as if ROUTE were the
page open: the website's frame with ``--public``, else the app's, with zero
badges, an empty status card and a pin that is not saved.

    python tools/ui_harness.py settings --port 9591
    python tools/ui_harness.py options.paper --seed seed.json
    python tools/ui_harness.py symbol --seed seed.json --kwargs '{"symbol": "SPY"}'
    python tools/ui_harness.py options.scanner --seed seed.json --public
    python tools/ui_harness.py desk --frame /desk --public

Not a test and never for prod: with a fake Bus no command is executed.

It serves LOOPBACK only, and refuses a port something already answers on - a
taken port otherwise fails to bind silently and you read the other server's
page. Stop a harness when you are done with it; they do not stop themselves.
"""
import argparse
import importlib
import json
import pathlib
import socket
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
for _p in (str(ROOT), str(ROOT / "webgui")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

# Loopback, never 0.0.0.0 (CLAUDE.md). ``ui.run`` with no host resolves to EVERY
# interface outside native mode - which is what each leftover harness bound.
HOST = "127.0.0.1"

# How long to wait for an answer. A real loopback listener accepts in ~1 ms, so
# this is a ~300x margin. It is bounded at all because on Windows a REFUSED
# connect is not immediate (measured 2.05 s unbounded), and refused is the
# common case - the port is free. On Linux a refusal returns at once.
PROBE_TIMEOUT_SEC = 0.3


def port_taken(port, host=HOST, timeout=PROBE_TIMEOUT_SEC):
    """Whether something already ANSWERS on ``host:port``.

    A connect, not a bind - and that difference is the whole point. Every
    harness before this bound ``0.0.0.0``, and on Windows binding ``127.0.0.1``
    on a port a wildcard listener holds SUCCEEDS (measured 2026-09-20). So a
    bind-probe reports a leftover's port as FREE, ``ui.run``'s own bind then
    fails quietly, the old server keeps answering, and you read its page.
    Asking whether anything answers cannot be fooled that way.

    Only a completed connect means taken. A refusal, a timeout or any other
    socket error means nothing is serving there.
    """
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect((host, port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def preflight_port(port):
    """Refuse, loudly, a port something already answers on.

    The alternative is silent: NiceGUI's bind fails, the OLD server keeps
    serving, and the page you open is that one. Measured 2026-09-20 - four
    leftover harnesses held 9593-9596 for two hours, serving code from before
    four later commits, and an agent measured one of them as its own page.
    """
    if port_taken(port):
        raise SystemExit(
            f"ui_harness: port {port} is already answering on {HOST}. Something "
            f"is serving there - often a harness left running earlier - and "
            f"starting here would fail to bind SILENTLY, so you would be reading "
            f"that server's page, not this one. Stop it, or pass another --port.")


def run_kwargs(args):
    """``ui.run``'s arguments. Split out so the bind address is testable
    without starting a server."""
    return {"host": HOST, "port": args.port, "dark": True, "reload": False,
            "show": False, "title": "ui harness"}


def parse_args(argv=None):
    """The command line. Split out so the argument handling is testable without
    starting a server."""
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("page", help="module under webgui/pages, e.g. settings or options.paper")
    ap.add_argument("--port", type=int, default=9591)
    ap.add_argument("--seed", help="JSON file of {view: payload} for the fake bus")
    ap.add_argument("--kwargs", default=None,
                    help="JSON object passed to render(). Some pages take "
                         "their subject as an argument rather than reading it "
                         "from the cache: symbol takes symbol, momentum level.")
    ap.add_argument("--public", action="store_true",
                    help="Render as the PUBLIC live origin does: shell.publish "
                         "with the published route map and a bus that refuses "
                         "commands, set before the page is imported (as "
                         "live_main does). For a page live_screens publishes.")
    ap.add_argument("--frame", default=None, metavar="ROUTE",
                    help="Draw the app's frame (rail, header, tab strip) around "
                         "the page, as if ROUTE (e.g. /desk) were open. With "
                         "--public it is the website's frame.")
    args = ap.parse_args(argv)
    if args.frame is not None and not args.frame.startswith("/"):
        ap.error("--frame takes a route, e.g. /desk")
    args.render_kwargs = {}
    if args.kwargs:
        try:
            parsed = json.loads(args.kwargs)
        except ValueError as exc:
            ap.error(f"--kwargs is not JSON: {exc}")
        # render(**x) needs a mapping; anything else fails much later, inside a
        # page build, with a traceback that says nothing about the command line.
        if not isinstance(parsed, dict):
            ap.error("--kwargs must be a JSON object, e.g. '{\"symbol\": \"SPY\"}'")
        args.render_kwargs = parsed
    return args


def harness_owner():
    """The private frame's hooks for a harness: nothing is counted, the status
    card is empty, and the pin flips the drawer in place without writing the
    ``nav_pinned`` setting (a harness must not change the owner's settings)."""
    import frame
    state = {"pinned": False}

    def _pin(drawer):
        state["pinned"] = not state["pinned"]
        drawer.props(f"width={frame.drawer_width(state['pinned'])}")
        if state["pinned"]:
            drawer.classes(add="nav-pinned")
        else:
            drawer.classes(remove="nav-pinned")

    return frame.OwnerHooks(
        badge_count=lambda _route: 0,
        on_row_dots=lambda *_a: None,
        on_group_dots=lambda *_a: None,
        on_tab_badge=lambda *_a: None,
        status_card=lambda: None,
        pinned=lambda: state["pinned"],
        on_pin=_pin,
    )


def main(argv=None):
    args = parse_args(argv)
    preflight_port(args.port)
    # The benign "parent slot of the element has been deleted" race - a timer
    # meeting a disconnect - that main.py filters (CLAUDE.md, ``ui_guard``). A
    # separate entrypoint must install it itself, or the harness prints a
    # traceback the running app deliberately swallows.
    from pages.ui_guard import install_deleted_slot_log_filter
    install_deleted_slot_log_filter()

    import bus_client
    from shared.bus import Bus
    bus_client._bus = Bus(fake=True)
    if args.seed:
        seed = json.loads(pathlib.Path(args.seed).read_text(encoding="utf-8"))
        for view, payload in seed.items():
            bus_client.bus().cache_set(f"cache:{view}", payload)

    from nicegui import ui

    import shell
    from pages.options import theme

    if args.public:
        # Before the page module is imported, in live_main's order: a page may
        # read which origin it is at import. The seed above is already in.
        import live_screens
        bus_client.set_read_only(True)
        shell.publish({**live_screens.PUBLIC_ROUTES, **live_screens.REPORT_ROUTES})

    if args.frame:
        # The frame's logo is a /static file, served as both entrypoints serve it.
        from nicegui import app
        app.add_static_files("/static", str(shell._STATIC_DIR))

    if args.page == "symbol":
        # The Symbol Snapshot frames a board that is a document of its own,
        # served beside the page with its pictures and typefaces.
        from nicegui import app as _app

        import snapshot_routes
        if not args.frame:
            _app.add_static_files("/static", str(shell._STATIC_DIR))
        snapshot_routes.register(_app, base="/ticker" if args.public else "/symbol",
                                 public=args.public)
        if args.public:
            import report_pages
            report_pages.register_public(_app, base="/ticker")

    def _build(**render_kwargs):
        # The page-level CSS both entrypoints inject, in their order: the app
        # surface and fields BEFORE the subtab row, whose own rules must win.
        # With --frame, the frame's CSS first, as main._layout injects it.
        if args.frame:
            import frame
            ui.add_css(frame._NAV_CSS)
        for css in (shell.TABLE_CSS, theme.SURFACE_CSS, theme.APP_FIELD_CSS,
                    shell.SUBTAB_CSS, shell.PANEL_SCROLL_CSS, theme.TYPOGRAPHY_CSS):
            if css:
                ui.add_css(css)
        if theme.FONT_HEAD_HTML:
            ui.add_head_html(theme.FONT_HEAD_HTML)
        # Index symbols without Schwab's $, as both entrypoints load it.
        import symbol_display
        ui.add_head_html(symbol_display.HEAD_HTML)
        ui.colors(**theme.QUASAR_COLORS)
        if args.frame:
            from shared import site_nav
            for css in (theme.NAV_THEME_CSS, theme.BRAND_CSS):
                if css:
                    ui.add_css(css)
            if theme.BRAND_FONT_HEAD_HTML:
                ui.add_head_html(theme.BRAND_FONT_HEAD_HTML)
            frame.build(args.frame,
                        owner=None if args.public else harness_owner(),
                        site_links=site_nav.site_links() if args.public else ())
        with ui.column().classes("ns-app w-full p-4 gap-3 pb-10"):
            importlib.import_module(f"pages.{args.page}").render(**render_kwargs)

    @ui.page("/")
    def _index():
        _build(**args.render_kwargs)

    if args.page == "symbol":
        # A tile opens ``<route>?symbol=``: serve the page at its own route
        # too, so a click in the harness lands where it does in the app.
        @ui.page("/ticker" if args.public else "/symbol")
        def _symbol(symbol: str | None = None):
            _build(symbol=symbol)

    ui.run(**run_kwargs(args))


if __name__ == "__main__":
    main()
