"""The PUBLIC read-only screens: a second NiceGUI process on its own origin.

Serves the screens in ``live_screens.SCREENS`` at ``live.neuralstrike.co``,
unauthenticated, to anyone. It renders the REAL page modules — the same ones the
app renders — so a published screen cannot drift from the private one.

⚠ THIS MODULE MUST NEVER ``import main``. main.py's body registers every
``@_page`` route, so importing it here would publish ``/terminate`` (Stop All
Services) and ``/settings`` to the internet, silently, while looking entirely
correct. The seam the pages need lives in ``shell.py``; every page reaches the
shell through it. ``tests/test_live_main.py`` pins the absence twice — at source
level here, and by running this file ALONE in a fresh interpreter and asserting
both that ``main`` never entered ``sys.modules`` and that the only routes served
are the published screens. The second is the one that can see a TRANSITIVE
import, which is how such a thing would actually arrive.

Read-only is enforced at four layers, of which this file installs three:

1. a Redis ACL user with read commands only (from ``REDIS_LIVE_URL``) — the
   STRUCTURAL one, enforced by the server rather than by this process. ⚠ It is
   the one layer that can be ABSENT while everything looks correct: unset, the
   Bus falls back to the stack's ordinary full read/write credential. Nothing
   in the generated unit sets the variable — the unit loads a FILE, and a
   forgotten line, an empty value or a typo all land in the same place. So
   ``resolve_acl_url`` warns and ``require_acl_url`` refuses to serve prod
   without it;
2. ``bus_client.set_read_only(True)`` — refuses every command enqueue, which on
   these pages covers ``gamma_analyze`` and ``gamma_explain`` (PAID Claude
   calls) and ``gamma_refresh`` / sentiment ``refresh`` (Schwab fetches against
   a budget already running 68-76k/day);
3. ``app_settings.freeze(...)`` — pins each screen's published state AND stops
   this process reading or racing the app's single-user settings.json;
4. (structural) no rail, no Settings, no Terminate, no Sign-out, no auth
   middleware — those routes do not exist in this process at all.

⚠ Order matters: 1-3 are installed BEFORE any page module is imported, so a page
cannot capture an unrefused bus, or the owner's real settings, at import time.
That is what the ``# noqa: E402`` imports below are buying, and the reason they
are not tidied up into one block at the top.

⚠ NEVER call ``main``'s ``sync_captured_autoclose_setting`` /
``sync_manual_paper_lifecycle_setting``, and do not grow a copy of them here
"for symmetry". They read like harmless ``app_settings.get`` readers and are
not: each then does ``bus_client.request(...)``, so they are cross-process
WRITERS to Tier-2 services. Against a frozen store they would read the PINNED
value and re-assert it — silently overriding whatever the owner deliberately
chose for the private app.
"""
import importlib
import logging
import os
import pathlib
import sys
import time
import urllib.parse

_HERE = pathlib.Path(__file__).resolve().parent
for _p in (str(_HERE.parent), str(_HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import app_settings                                   # noqa: E402
import bus_client                                     # noqa: E402
import live_screens                                   # noqa: E402
import live_site_config                               # noqa: E402
from shared import site_nav                            # noqa: E402

from repo_paths import (ENV_NAME, LIVE_HOST,          # noqa: E402
                        NICEGUI_LIVE_PORT, REDIS_DB, REPO_ROOT)

log = logging.getLogger("webgui.live")

# The environment variable carrying the read-only Redis ACL user. Named once so
# every message below spells it the same way the operator has to type it.
ACL_URL_VAR = "REDIS_LIVE_URL"


def _db_index(url):
    """The Redis DB index a connection URL selects, or ``None`` if it names none.

    ``redis://user:pw@host:6379/1`` selects db 1. The index is the URL's PATH,
    which is precisely why it is worth reading back out: ``REDIS_LIVE_URL``
    carries it, so it BYPASSES ``repo_paths.REDIS_DB`` -- the one value that
    keeps dev off prod's data. A URL copied from prod's env file into dev's
    points dev's public process at **prod db 0**, and every published screen
    then renders prod's real book while looking like dev.

    Returns ``None`` rather than 0 for a URL with no path, because "unstated"
    and "explicitly db 0" are different claims and only one of them is worth
    warning about.
    """
    try:
        path = urllib.parse.urlparse(url).path.strip("/")
    except ValueError:                      # a malformed URL is the Bus's problem
        return None
    return int(path) if path.isdigit() else None


def resolve_acl_url(environ=None):
    """``REDIS_LIVE_URL`` from the environment, with the fallback made LOUD.

    Unset, this returns ``None`` and ``Bus`` falls back to ``MEMURAI_URL`` --
    **the same full read/write credential every service in the stack holds**.
    That is layer 1 of the four this file's docstring lists, and it is the only
    one the server rather than this process enforces, so losing it silently is
    the whole four-layer design quietly becoming three.

    ⚠ This function only WARNS. Refusing is :func:`require_acl_url`'s job, and
    it is deliberately a separate step: importing this module must stay possible
    on a box with no ACL user (the test suite does it, and so does anyone
    reading the route table), while SERVING without one must not.

    It also warns when the URL selects a Redis DB other than this checkout's --
    see :func:`_db_index`.
    """
    environ = os.environ if environ is None else environ
    url = (environ.get(ACL_URL_VAR) or "").strip() or None
    if url is None:
        log.warning(
            "%s is not set: the PUBLIC read-only screens will connect to Redis "
            "as the stack's ordinary full read/write user. The Redis ACL is the "
            "only read-only layer the SERVER enforces; without it the four-layer "
            "design is three, all of them in-process.", ACL_URL_VAR)
        return None
    db = _db_index(url)
    if db is not None and db != REDIS_DB:
        log.warning(
            "%s selects Redis db %s but this is the %r checkout, which uses db "
            "%s. The public screens will publish ANOTHER environment's data.",
            ACL_URL_VAR, db, ENV_NAME, REDIS_DB)
    return url


def require_acl_url(url, env_name=ENV_NAME):
    """Refuse to SERVE prod's public origin without the read-only credential.

    **Prod refuses; anything else warns and continues.** The asymmetry is the
    whole decision, and both halves cost something:

    * In **prod** this process is on the public internet with no login. Starting
      it holding a credential that can ``SET`` every cache key and ``XADD`` every
      command stream is exactly the failure this repo keeps paying for -- a
      control that reads as configured and does not exist. A refusal is loud,
      lands in ``systemctl --user --failed`` next to a journal line naming the
      variable, and is recoverable in the seconds it takes to add one line to
      ``.env.live``. The cost is that the public screens are down until then;
      the alternative cost is that they are up and unprotected, which nothing
      reports.
    * In **dev** the origin is not fronted by Caddy at all -- the Caddyfile
      generator refuses to run outside prod -- so there is no public exposure to
      protect, and a dev box may legitimately have no ACL user provisioned.
      Refusing there would block the standing rule that work is *verified
      running in dev* before it is promoted, which buys nothing.

    ⚠ Called from the ``__main__`` block, NOT from the module body. Import must
    stay possible without the credential (see :func:`resolve_acl_url`).

    **Set is not enough: the URL must name a user that is not ``default``.** A
    URL with no user IS the default user, and that is the stack's full
    read/write identity (audit SE-04). Whether the named user can in fact write
    is :func:`require_read_only`'s question, asked of the server itself.
    """
    if url:
        user = acl_user(url)
        if user and user.lower() != "default":
            return
        problem = (
            f"{ACL_URL_VAR} does not name a read-only user: it connects as the "
            f"DEFAULT Redis user, which is the stack's full read/write identity.")
        if env_name == "prod":
            raise SystemExit(
                f"refusing to serve the PUBLIC live screens: {problem}\n"
                f"Put the read-only ACL user in the URL "
                f"(redis://live:<password>@127.0.0.1:6379/<db>) in this "
                f"checkout's .env.live and restart.")
        log.warning("%s Allowed because this is the %r checkout; prod refuses.",
                    problem, env_name)
        return
    if env_name == "prod":
        raise SystemExit(
            f"refusing to serve the PUBLIC live screens without {ACL_URL_VAR}.\n"
            f"Unset, this process connects to Redis as the stack's ordinary "
            f"full read/write user -- on an origin with no login.\n"
            f"Put the read-only ACL user's URL in {ACL_URL_VAR} in this "
            f"checkout's .env.live and restart.")
    log.warning(
        "serving the public live screens WITHOUT %s. Allowed because this is "
        "the %r checkout, whose live origin is not fronted by the edge; prod "
        "refuses.", ACL_URL_VAR, env_name)


def acl_user(url):
    """The user a Redis URL names, or None."""
    try:
        return urllib.parse.urlsplit(url or "").username or None
    except ValueError:
        return None


# Where the probe tries to write: a cache key (what a write credential could
# overwrite) and a command stream (what it could enqueue). A key outside both
# would be refused by the ACL's key patterns alone and prove nothing.
PROBE_CACHE_KEY = "cache:__live_acl_probe__"
PROBE_STREAM = "cmd:__live_acl_probe__"

# How long to keep trying when Redis does not answer before giving up.
PROBE_TRIES = 6
PROBE_WAIT_SEC = 5.0


def write_probe(client) -> str:
    """Ask the SERVER whether this credential can write.

    ``denied`` - both writes were refused, which is the only passing answer;
    ``allowed`` - at least one write went through (and was removed again);
    ``unreachable`` - Redis did not answer, so nothing is known.

    This is the one check that cannot be satisfied by configuration that merely
    looks right: the URL's user name is what the operator typed, and this is
    what Redis does with it.
    """
    import redis

    wrote = []
    for attempt, key in ((lambda: client.set(PROBE_CACHE_KEY, "1", ex=5), PROBE_CACHE_KEY),
                         (lambda: client.xadd(PROBE_STREAM, {"probe": "1"}, maxlen=1),
                          PROBE_STREAM)):
        try:
            attempt()
            wrote.append(key)
        except redis.exceptions.NoPermissionError:
            continue
        except redis.exceptions.ResponseError as exc:
            if "NOPERM" in str(exc).upper():
                continue
            return "unreachable"
        except Exception:  # noqa: BLE001 - a connection fault, a timeout
            return "unreachable"
    if not wrote:
        return "denied"
    try:
        client.delete(*wrote)
    except Exception:  # noqa: BLE001 - the cache key expires; the stream is inert
        pass
    return "allowed"


def require_read_only(probe, env_name=ENV_NAME):
    """Refuse to SERVE prod's public origin with a credential that can write.

    ``probe`` is a zero-argument callable returning :func:`write_probe`'s
    answer. In prod only ``denied`` serves: ``allowed`` refuses at once, and
    ``unreachable`` is retried (Redis may still be starting) and then refused,
    because an answer nobody got is not a pass. Dev warns and serves, for the
    reason :func:`require_acl_url` gives.
    """
    answer = "unreachable"
    for attempt in range(PROBE_TRIES):
        answer = probe()
        if answer != "unreachable" or env_name != "prod":
            break
        if attempt + 1 < PROBE_TRIES:
            time.sleep(PROBE_WAIT_SEC)
    if answer == "denied":
        return
    what = ("the Redis credential in %s can WRITE" % ACL_URL_VAR
            if answer == "allowed" else
            "Redis did not answer, so the credential's rights could not be checked")
    if env_name == "prod":
        raise SystemExit(
            f"refusing to serve the PUBLIC live screens: {what}.\n"
            f"The public process must connect as an ACL user that can read and "
            f"subscribe only (docs/dev-prod-environments.md, section 2 step 4b).")
    log.warning("%s. Allowed because this is the %r checkout; prod refuses "
                "to serve unless a write is denied.", what, env_name)


# ── The refusals, installed before any page module is imported ───────────────
# Layer 1: the read-only Redis ACL user. Unset -> the ordinary URL, WARNED about
# here and REFUSED outright before serving in prod (require_acl_url, below).
_ACL_URL = resolve_acl_url()
bus_client.set_url(_ACL_URL)
bus_client.set_read_only(True)
# The screens' pins, then the website's own defaults (config/live_site.toml:
# the ticker, and how the Dealer Positioning page opens).
app_settings.freeze({**live_screens.SETTINGS_PINS, **live_site_config.pins()})

import frame                                          # noqa: E402 - the seam: never main
import shell                                          # noqa: E402
import symbol_display                                 # noqa: E402
from nicegui import app as nicegui_app                # noqa: E402
from nicegui import ui                                # noqa: E402
from pages.options import theme                       # noqa: E402
from pages import ticker                             # noqa: E402

# Layer 5, and the only one a PAGE can act on: this process says which origin it
# is, so a page can decline to draw a control that cannot work here. The pages
# read it through ``shell.may_enqueue()``; ``bus_client``'s refusal above stays
# the backstop. Both, not either — relying on the refusal alone leaves live
# buttons that raise a full traceback into journald on every anonymous click.
#
# ⚠ Called BEFORE any page module is imported, for the same reason as 1-3.
#
# It also hands over the private→published ROUTE MAP, so a page's click-through
# lands where that page actually lives here (``/options/matrix`` is published at
# ``/opportunity``) and draws no link at all for a page this origin does not
# serve. The map is DERIVED from the screen table — see
# ``live_screens._public_routes`` — and passed IN rather than imported by
# ``shell``, which must stay a leaf module.
shell.publish({**live_screens.PUBLIC_ROUTES, **live_screens.REPORT_ROUTES})

# NiceGUI's benign "parent slot of the element has been deleted" record - a
# timer meeting a disconnect (CLAUDE.md, ``ui_guard``) - dropped here as main.py
# drops it. This is the process with the MOST disconnects, every anonymous
# visitor closing a tab, so without it this journal is the noisiest place that
# traceback appears. After all five layers above, not up with the imports: it
# touches no page, but nothing from ``pages`` belongs above the refusals.
from pages.ui_guard import install_deleted_slot_log_filter  # noqa: E402

install_deleted_slot_log_filter()

_STATIC_DIR = shell._STATIC_DIR

# ── the ONE non-page route this process serves ───────────────────────────────
# ⚠ A DELIBERATE ADDITION TO "the published routes and nothing else", and it is
# published to the internet like everything else here.
#
# The header's brand mark is ``[brand].mark`` — a URL under ``/static`` — and
# this process serves its own ASGI app. Measured on prod before this line
# existed: ``127.0.0.1:8500/static/img/neuralstrike-mark.svg`` answered 200 (the
# app mounts it) and ``:8501`` answered 404, so a published header would have
# drawn a broken-image icon while the markup read as entirely correct.
#
# ⚠ Mounting a DIRECTORY publishes every file in it, now and later. This tree is
# seven files — three alert WAVs and four brand images — with no config, no
# credentials and no data under it; ``webgui/data`` is a different tree and is
# NOT mounted, which is also why ``/voice`` does not exist in this process.
# ``tests/test_live_main.py`` pins both halves: that this is the only route
# beyond the published screens, and that nothing but bundled assets lives here.
#
# Guarded on ``is_dir()`` exactly as ``main.py``'s mount is: a checkout without
# the directory must degrade to a wordmark, not fail to start over chrome.
if _STATIC_DIR.is_dir():
    nicegui_app.add_static_files("/static", str(_STATIC_DIR))
else:                                   # pragma: no cover - a broken checkout
    log.warning("no static directory at %s: the public header will render the "
                "wordmark without its mark", _STATIC_DIR)

# ── how long a tab's storage lives ───────────────────────────────────────────
# The public Calculator hands its position to the public Simulator through
# ``app.storage.tab`` (``pages/options/public_handoff.py``), per browser tab and
# in this process's memory. NiceGUI's default keeps a tab's store for 30 DAYS
# after its last change (``Storage.max_tab_storage_age``, nicegui/storage.py;
# pruned every 10 s by ``prune_tab_storage``, nicegui/app/app.py). On an
# unauthenticated origin every anonymous tab would hold its dict for a month -
# memory growth this process's MemoryMax would eventually answer by dying. An
# hour covers a visit; nothing here is meant to outlive one.
# ``[visitor] handoff_keep_min`` in config/tools_public.toml, read ONCE here, so
# a change needs a restart of this process.
from shared import public_tools  # noqa: E402 - stdlib, config and validators only

nicegui_app.storage.max_tab_storage_age = public_tools.handoff_keep_min() * 60

# The page's content column: ``main._layout``'s own, so a published page sits
# exactly where the private one does inside the one frame both origins build.
# ``pb-10`` clears the fixed market-summary marquee, which this process mounts
# too (2026-09-21).
#
# ⚠ Deliberately NOT ``theme.PAGE``. That token is a rounded, bordered, padded
# radial-gradient panel, and ``_layout`` does not apply it — the published pages
# supply their own top-level wrap and background (``kit.page()``), so wrapping
# them again would draw a second frame around each.
_CONTENT = "ns-app w-full p-4 gap-3 pb-10"
# The one disclaimer under every public screen (audit UI-17/22): the site's
# own sentence, ``site_nav.DISCLAIMER``, small and muted below the content.
_DISCLAIMER = f"text-[11px] {theme.MUTED} pt-2"


def _render(screen, **query) -> None:
    """Import and render one screen inside the app's frame, in its public mode."""
    # The frame's own stylesheet FIRST, as ``main._layout`` injects it: the rail,
    # the tab strip, the market pill and the phone block. Then the PAGE-level CSS
    # ``_layout`` injects, in ``_layout``'s own order -- all three style widgets
    # the page itself mounts, so without them the published /opportunity and /flow tables lose their sticky Deep Slate
    # headers, /net-premium-flow's group picker draws as stock Quasar tabs, and the
    # published /desk's panels clip their rows and then scroll the whole document
    # sideways. They live in ``shell`` precisely because this process cannot
    # import ``main``.
    ui.add_css(frame._NAV_CSS)
    ui.add_css(shell.TABLE_CSS)
    # The app surface and the boxed fields, as in ``_layout``. BEFORE
    # SUBTAB_CSS: APP_FIELD_CSS also carries generic .q-tab rules at the same
    # specificity as .compact-subtabs', so injection order decides - and the
    # subtab row's own look must win.
    ui.add_css(theme.SURFACE_CSS)    # page ground + default card frame
    ui.add_css(theme.APP_FIELD_CSS)  # boxed fields on every page, under .ns-app
    ui.add_css(shell.SUBTAB_CSS)
    ui.add_css(shell.PANEL_SCROLL_CSS)
    # The app-wide text presentation ``_layout`` injects. Not nav chrome: it is
    # the font and the text-category sizes from ``config/theme.toml``, and
    # without them a published page renders in a different typeface from the
    # private one it is supposed to mirror. ``add_head_html``/``add_css`` during
    # a page build are client-scoped, so this is per-page, as in the app.
    if theme.FONT_HEAD_HTML:
        ui.add_head_html(theme.FONT_HEAD_HTML)
    if theme.TYPOGRAPHY_CSS:
        ui.add_css(theme.TYPOGRAPHY_CSS)
    if theme.NAV_THEME_CSS:
        ui.add_css(theme.NAV_THEME_CSS)   # config/theme.toml [menu], as in _layout
    # Quasar's colour variables (accent primary, palette dark / dark_page), as in ``_layout``.
    ui.colors(**theme.QUASAR_COLORS)
    # The brand identity, in ``main._layout``'s own order. The header's wordmark
    # is two gradients clipped to text, which the bundled Tailwind JIT will not
    # emit — so without BRAND_CSS it paints two TRANSPARENT words, i.e. nothing
    # at all. The brand font is loaded SEPARATELY from the body font above
    # ([brand].font_url against [typography].font_url): it styles the wordmark
    # only, never the data tables.
    if theme.BRAND_FONT_HEAD_HTML:
        ui.add_head_html(theme.BRAND_FONT_HEAD_HTML)
    ui.add_css(theme.BRAND_CSS)
    # Index symbols without Schwab's $ (SPX, not $SPX); futures keep /ES.
    ui.add_head_html(symbol_display.HEAD_HTML)
    module = importlib.import_module(f"pages.{screen.module}")
    # THE APP'S FRAME, in its public mode (docs/plans/2026-12-04-one-site-
    # design.md): the rail of only this origin's pages, the header with the
    # breadcrumb, the session clock and the market pill, the group tab strip,
    # and the public site's own menu at the rail's foot. No owner hooks, so no
    # account or System rows, no dots, no badges, no status card -- and the
    # logo is a link to the site's Home.
    frame.build(screen.private_route, owner=None,
                site_links=site_nav.site_links())
    with ui.column().classes(_CONTENT):
        # ``query`` is the dossier's ``?symbol=`` (see ``_register``) and is
        # empty for every other screen.
        module.render(**screen.kwargs, **query)
        ui.label(site_nav.DISCLAIMER).classes(_DISCLAIMER)
    # The market-summary marquee, as ``main._layout`` mounts it on every page.
    # A pure READER — the one view it polls (``ticker.VIEW``, the published
    # market report's summary) is never the owner's book, and it enqueues
    # nothing — so it is
    # the same component on both origins rather than a public copy. It honours
    # ``ticker_enabled`` / ``ticker_speed``, which the frozen store answers:
    # ``ticker_enabled`` from config/live_site.toml (off as shipped),
    # ``ticker_speed`` from DEFAULTS (60 s). ``ui.footer`` is fixed-position, so its DOM order
    # does not matter; ``_CONTENT``'s ``pb-10`` keeps it off the last row.
    ticker.render_ticker(screen.route)


def _register(screen):
    """Register one screen's route, and hand back the page function.

    ⚠ ``screen`` is bound by THIS FUNCTION'S PARAMETER, which is what makes each
    route render its own screen. A closure over the ``for`` variable below would
    make every route render the LAST one — a bug that reads as "the site works"
    until you open a second tile.

    ⚠ And the binding is done here rather than as a ``def _page(_s=screen)``
    default, because NiceGUI hands the page function's signature to FastAPI: a
    parameter becomes a QUERY PARAMETER a stranger can set. Measured —
    ``GET /desk?_s=anything`` replaced the Screen with the string ``'anything'``,
    which reaches ``_render`` and its ``import_module(f"pages.{screen.module}")``.
    The page function below takes no arguments, so there is nothing to inject.
    """
    # No per-page ``favicon=``. The app has one per route because the owner runs
    # a dozen tabs and the colour is how they tell them apart; a public site
    # wants one mark. And a per-page favicon is not free: NiceGUI registers a
    # ``<route>/favicon.ico`` route for each, which on the SHARED global app
    # object means one more path per screen that the private app's auth sweep would
    # then be enumerating on this process's behalf. ``ui.run(favicon=…)`` below
    # is the fallback ``get_favicon_url`` reads when a page declares none.
    title = f"{screen.title} · {theme.BRAND_NAME}"
    if screen.symbol_param:
        # The ONE deliberate query parameter (``Screen.symbol_param``): a
        # symbol's board must be linkable. A string anyone can type, so it reaches
        # nothing until ``pages.symbol.render`` has allow-listed it through
        # ``shared.symbols.clean_symbol``, as the private ``/symbol`` does.
        @ui.page(screen.route, title=title)
        def _symbol(symbol: str | None = None) -> None:
            _render(screen, symbol=symbol)
        return _symbol

    @ui.page(screen.route, title=title)
    def _page() -> None:
        _render(screen)
    return _page


for _screen in live_screens.SCREENS:
    _register(_screen)


# The Symbol Snapshot's board: the document the symbol screen frames and the
# figures it polls. Two plain GET routes under that screen's own path. Each
# takes ``?symbol=``, a string anyone can type: ``snapshot_routes`` allow-lists
# it (``clean_symbol``) before it names a view, and answers "Not covered"
# for anything the app does not hold. ``report_pages`` adds the two addresses a
# finished Deep Dive and AI Query open at, under the same path and the same
# allow-list; opening one builds nothing. Nothing here writes or enqueues.
import report_pages  # noqa: E402
import snapshot_routes  # noqa: E402

for _symbol_screen in live_screens.SCREENS:
    if _symbol_screen.symbol_param:
        snapshot_routes.register(nicegui_app, base=_symbol_screen.route, public=True)
        report_pages.register_public(nicegui_app, base=_symbol_screen.route)


def _register_retired(route, target):
    """A permanent redirect from a route an earlier screen table published.

    A plain FastAPI route, not a page: it renders nothing and opens no socket.
    It takes NO parameter, for the reason ``_register`` gives, and the target is
    a fixed path from ``live_screens.RETIRED_ROUTES``, never anything from the
    request."""
    from fastapi.responses import RedirectResponse

    @nicegui_app.get(route, include_in_schema=False)
    def _moved() -> RedirectResponse:
        return RedirectResponse(target, status_code=308)
    return _moved


for _old, _new in live_screens.RETIRED_ROUTES.items():
    _register_retired(_old, _new)


def isolation_warning(env_file=None):
    """A sentence when this process can read the stack's ``.env``, else None.

    Audit SE-09: the stack's ``.env`` holds ``PROXY_SHARED_SECRET``, all the
    proxy's order route asks for. Under the system unit with its own user it
    cannot be read; still on the user unit, it can, and the journal says so at
    every start. A warning, never a refusal: the public screens must not go dark
    on a box that has not had the system unit installed yet."""
    path = pathlib.Path(env_file) if env_file is not None else REPO_ROOT / ".env"
    try:
        readable = path.is_file() and os.access(path, os.R_OK)
    except OSError:
        readable = False
    if not readable:
        return None
    return (f"the public process can read {path}, the stack's secrets (audit "
            "SE-09): install the system unit that runs it under its own user")


if __name__ in {"__main__", "__mp_main__"}:
    # ⚠ BEFORE ui.run, and this ordering is the point: a check that runs after
    # the server is listening has already served the first anonymous request
    # with the stack's write credential in hand.
    require_acl_url(_ACL_URL)
    # And ask Redis itself: a URL that names a user says nothing about what the
    # user may do. Prod serves only when a write is refused.
    require_read_only(lambda: write_probe(bus_client.bus()._r))
    _isolation = isolation_warning()
    if _isolation:
        log.warning(_isolation)
    # A freeze of the event loop logs where the loop is stuck (the journal).
    import loop_watch
    nicegui_app.on_startup(lambda: loop_watch.start("webgui_live"))
    # 127.0.0.1 only. Caddy terminates TLS for LIVE_HOST and is the only thing
    # that should ever talk to this port — the same rule the app follows, and
    # for the same reason. ⚠ Never widen this to 0.0.0.0.
    ui.run(host="127.0.0.1", port=NICEGUI_LIVE_PORT,
           title=f"{theme.BRAND_NAME} Live ({LIVE_HOST})",
           favicon=_STATIC_DIR / "img" / "favicon.ico",
           dark=True, reload=False, show=False)
