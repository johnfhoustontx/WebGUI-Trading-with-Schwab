"""NiceGUI multi-page shell for the Trading With Schwab webgui app.

A single NiceGUI server with a left-nav per feature. Each feature gets its own
page route; in Phase 2 the page bodies are stubs that Phase 3 replaces with the
ported engines. A proxy-down banner is shown on every page when the
schwab-proxy (:8100) is unreachable.

Run order: start schwab-proxy first, then ``python webgui/main.py``.
"""
import html
import pathlib
import sys
from contextlib import contextmanager

# Runtime sys.path glue (mirrors conftest for non-test execution).
_REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
for _p in (str(_REPO_ROOT), str(_REPO_ROOT / "webgui")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from fastapi import Request  # noqa: E402
from fastapi.responses import HTMLResponse, RedirectResponse, Response  # noqa: E402
from nicegui import app, run, ui  # noqa: E402

import datetime as _dt  # noqa: E402
import logging  # noqa: E402
import time as _time  # noqa: E402
from zoneinfo import ZoneInfo as _ZoneInfo  # noqa: E402

import alerts  # noqa: E402
import app_settings  # noqa: E402
import auth  # noqa: E402
import auth_middleware  # noqa: E402
import bus_client  # noqa: E402
import login_page  # noqa: E402
import login_push  # noqa: E402
import proxy  # noqa: E402
import symbol_display  # noqa: E402
from pages.options import theme  # noqa: E402  (config/theme.toml typography + menu)
from pages.ui_guard import guard_async  # noqa: E402
from pages.ui_guard import install_deleted_slot_log_filter  # noqa: E402
from repo_paths import APP_HOST, NICEGUI_PORT, SERVICE_URLS, SERVICES_TOML  # noqa: E402
from shared.config_toml import toml_loader  # noqa: E402  (the proxy-check interval)

# The page-to-shell seam now lives in shell.py so a page never imports main --
# see that module's docstring. Re-exported here because pages and tests have
# reached for main.set_breadcrumb_leaf since 2026-07.
from shell import (_CRUMB_CONTEXT, _CRUMB_LEAF, _SUBTAB_SLOT,  # noqa: F401,E402
                   _breadcrumb_leaf, _view_name, bind_breadcrumb_leaf,
                   play_alert, set_breadcrumb_leaf, subtab_slot)

# The three PAGE-level CSS blocks a published page's own widgets depend on --
# sticky table headers, the subtab row, and the dashboard panels' contained
# horizontal scroll -- also live in shell.py, for the same reason:
# `live_main.py` injects them and cannot import this module. TABLE_CSS is
# aliased to the old private name because `_TABLE_CSS` has been reached for
# since 2026-06.
from shell import PANEL_SCROLL_CSS, SUBTAB_CSS, TABLE_CSS  # noqa: E402

# The brand lockup builders, likewise: `live_main.py` draws the same lockup in
# the public screens' header and cannot import this module. Re-exported because
# the tests have called `main.brand_lockup_html` since it was written.
# `_STATIC_DIR` comes from there too -- it is the tree the mark is resolved
# against AND the one mounted at /static below, and two constants for one
# directory would drift.
from shell import (_STATIC_DIR, brand_lockup_html,  # noqa: F401,E402
                   brand_mark_src)

_TABLE_CSS = TABLE_CSS

import logging_setup  # noqa: E402

# The rail, header and tab strip moved to frame.py (2026-12-04) so the public
# process can build the same frame without importing this module. Re-exported
# under their old names: pages and tests have reached them through ``main``.
import frame  # noqa: E402
from frame import (  # noqa: F401,E402 -- re-exports, read by tests/test_shell.py and test_frame.py
    LOGOUT_ROUTE, MARKET_NEWS_CHILDREN, MORE_CHILDREN, NAV_SECTIONS,
    NAV_WIDTH_OPEN, NAV_WIDTH_RAIL, OPTIONS_CHILDREN, OPTIONS_RAIL,
    SENTIMENT_CHILDREN, SETTINGS_CHILDREN, STRATEGY_TOOLS_CHILDREN,
    SYSTEM_DANGER_ROUTE, SYSTEM_RAIL, SYSTEM_SECTION, TRADE_CHILDREN, FLAT_NAV,
    _NAV_CSS, _NAV_GROUPS, _NAV_LABEL, _PILL_BY_PHASE, _PILL_REFRESH_SEC, _alert_dot,
    _count_badge, _group_children, _help_tooltip, _nav_danger_link, _nav_icon,
    _nav_section_header, _sec_group, _sec_page, _set_alert, _set_badge,
    breadcrumb_trail, drawer_width, market_pill_next, market_pill_parts,
    market_status_parts,
    mount_market_pill, nav_pin_tooltip, window_title)

# Persist our own log the way the six services already do. Without this the
# webgui logger has no handler at all, so everything it says lives and dies in
# the console - gone when a WT tab closes. Must run BEFORE the filter install
# below so the filter applies to the handler we just added.
logging_setup.install_file_logging()

# Silence the benign NiceGUI timer-disconnect-race traceback ("The parent slot of
# the element has been deleted.") — it escapes the ui_guard callback decorators
# (raised by Timer._run_in_loop BEFORE the callback runs) and is logged by
# NiceGUI's default handler. See pages/ui_guard.py.
install_deleted_slot_log_filter()

# Serve bundled static assets (alert sounds, brand images) at /static.
# `_STATIC_DIR` is imported from `shell` above; `live_main.py` mounts the very
# same directory on the public origin, for the brand mark.
if _STATIC_DIR.is_dir():
    app.add_static_files("/static", str(_STATIC_DIR))

# Generated Desk voice clips at /voice. Created eagerly rather than guarded on
# ``is_dir()`` like /static above: this directory is BUILT at runtime, so on a
# fresh clone the guard would skip the mount and every clip would 404 until a
# restart. See webgui/voice.py.
_VOICE_DIR = _REPO_ROOT / "webgui" / "data" / "voice"
try:
    _VOICE_DIR.mkdir(parents=True, exist_ok=True)
    app.add_static_files("/voice", str(_VOICE_DIR))
except OSError:
    logging.getLogger("webgui").warning(
        "voice clip directory unavailable — Desk spoken alerts are off",
        exc_info=True)


# ── Authentication ────────────────────────────────────────────────────────────
# The gate is mounted at MODULE scope, not inside the ``__main__`` guard at the
# foot of this file. ``ui.run()`` lives in that guard, so a middleware added
# there would not exist under pytest -- tests and production would run different
# wiring, which is precisely the bug class this repo keeps paying for (a guard
# green against a shape the producer never emits).
#
# ⚠ AND IT MUST BE IDEMPOTENT. In production this script runs as ``__main__``,
# so anything that later does ``import main`` -- a test, a tool, or a module
# doing it lazily inside a handler to dodge an import cycle -- re-executes this
# file as a SECOND module object, after NiceGUI has started. Starlette's
# ``add_middleware`` raises ``RuntimeError`` once the middleware stack is built,
# so an unguarded call here would not merely double the gate: it would 500 every
# page on the way through. The flag lives on ``app``, which is the one NiceGUI
# singleton both module objects share.
_AUTH_GATE_FLAG = "_neuralstrike_auth_gate_installed"


def install_auth_gate() -> bool:
    """Mount ``AuthGate`` once. True if this call is the one that mounted it.

    The gate gets its OWN default credential providers, deliberately.
    ``auth_middleware.default_session_key`` / ``default_epoch`` already catch
    ``CredentialsError`` and return None, which the gate reads as default-deny;
    a provider hand-rolled here that let that error escape would turn a corrupt
    credentials file from "a login page" into an unhandled exception on every
    route, publicly.
    """
    if getattr(app, _AUTH_GATE_FLAG, False):
        return False
    app.add_middleware(auth_middleware.AuthGate)
    setattr(app, _AUTH_GATE_FLAG, True)
    return True


install_auth_gate()

_CT = _ZoneInfo("America/Chicago")


def sync_captured_autoclose_setting() -> None:
    """Re-assert the captured auto-close toggle to options_svc at startup (best-effort).

    ``captured_autoclose_enabled`` is a webgui setting that gates the service's
    scheduled captured-manage cycle. The service defaults to ENABLED on a missing
    key, so a wiped/restarted Memurai would silently resume auto-close while the GUI
    showed it off — settings.json is the source of truth, so restate it every
    startup. Never raises (a down bus must not stop the web GUI from booting)."""
    try:
        enabled = bool(app_settings.get("captured_autoclose_enabled"))
        bus_client.request("options", {"type": "set_autoclose",
                                       "args": {"enabled": enabled}})
    except Exception:  # noqa: BLE001
        logging.getLogger("webgui").warning(
            "captured autoclose setting resync failed", exc_info=True)


def sync_manual_paper_lifecycle_setting() -> None:
    """Re-assert the manual-paper break-even-lifecycle toggle to options_svc at
    startup (best-effort).

    ``manual_paper_lifecycle_enabled`` is a webgui setting (default OFF) that
    gates the manual paper account's opt-in captured-style lifecycle. Mirrors
    ``sync_captured_autoclose_setting``: settings.json is the source of truth, so
    restate it every startup — a wiped/restarted Memurai defaults the service's
    own copy back OFF too, but an explicit user ON must still be re-asserted.
    Never raises (a down bus must not stop the web GUI from booting)."""
    try:
        enabled = bool(app_settings.get("manual_paper_lifecycle_enabled"))
        bus_client.request("options", {"type": "set_manual_paper_lifecycle",
                                       "args": {"enabled": enabled}})
    except Exception:  # noqa: BLE001
        logging.getLogger("webgui").warning(
            "manual paper lifecycle setting resync failed", exc_info=True)


def notify_desktop(title: str, body: str) -> None:
    """Fire a desktop Notification if permission was granted (best-effort)."""
    safe = body.replace("'", "\\'")
    ui.run_javascript(
        "(() => { if (window.Notification && Notification.permission === 'granted') "
        f"new Notification('{title}', {{ body: '{safe}' }}); }})()")

_EXPLAIN_EMPTY = (
    "<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"utf-8\">"
    "<title>Gamma Explain</title></head>"
    "<body style=\"font-family:system-ui,sans-serif;background:#0c0f15;color:#e9edf3;padding:40px;\">"
    "<h3>No Gamma Explain generated yet</h3>"
    "<p>Open the Gamma page and click <b>Explain</b> first.</p></body></html>")


def explain_html(payload):
    """Standalone infographic HTML from the cached gamma_explain payload (or a
    friendly placeholder)."""
    html = (payload or {}).get("html")
    return html if isinstance(html, str) and html.strip() else _EXPLAIN_EMPTY


# ── Sign in / sign out ───────────────────────────────────────────────────────
# Raw routes, not ``@ui.page``s, and that is the load-bearing choice: a NiceGUI
# login would need ``/_nicegui_ws/`` and ``/_nicegui/*`` open before
# authentication, which is what stops the websocket being a real boundary. It
# would also submit over that websocket, where a cookie cannot be set. So the
# whole open list is ``/login`` plus the favicon -- see
# ``auth_middleware.OPEN_PATHS``, and do not widen it.
#
# ``/logout`` is deliberately NOT open. Clearing a cookie nobody presented is a
# no-op, and the gate already sends a signed-out visitor to the same place this
# route would.

# The cookie attributes, in ONE place, applied to both cookies.
#
# ⚠ ``Secure`` is unconditional and must never be derived from the request
# scheme. Behind Caddy this app sees plain HTTP on loopback, so a
# scheme-conditional flag would ship Secure-less cookies in production while
# looking perfectly correct in every local test -- the single most likely way to
# get this wrong.
#
# ⚠ No ``domain=``. A ``Domain=neuralstrike.co`` cookie is sent to that host and
# EVERY subdomain, so the session that signs into this app would travel to the
# public marketing page and to any third-party embed it ever carries, on every
# page view. Host-only is what makes the separate hostname a boundary at
# all; ``set_cookie`` omits the attribute when ``domain`` is None, and a test
# pins that it stays absent.
_COOKIE_KW = dict(path="/", httponly=True, secure=True, samesite="lax")


def _set_auth_cookie(response: Response, name: str, value: str,
                     max_age: int) -> None:
    response.set_cookie(name, value, max_age=max_age, **_COOKIE_KW)


def _clear_auth_cookie(response: Response, name: str) -> None:
    response.delete_cookie(name, **_COOKIE_KW)


def login_target(candidate) -> str:
    """Where a successful sign-in lands: ``next`` if it is safe, else the Desk.

    ``login_page.safe_next`` is the ONE validator for the site-relative part --
    not re-implemented here. What this adds is the one path that is safe and
    still wrong: ``/logout``. The gate refuses a signed-out visitor's
    ``GET /logout`` with ``?next=/logout``, so honouring it would sign the user
    in and immediately back out, leaving them at the login form they just
    completed with no error and nothing to do differently.
    """
    target = login_page.safe_next(candidate)
    return login_page.DEFAULT_NEXT if target == login_page.LOGOUT_ROUTE else target


def _client_ip(request: Request) -> str:
    """The address the failed-attempt backoff counts against.

    ⚠ BEHIND A REVERSE PROXY THE PEER IS THE PROXY. Every request through Caddy
    arrives from 127.0.0.1, so keying the per-client lockout on the peer would
    file the whole internet under one address -- and the per-client penalty
    ramps to 900 s where the global one is deliberately 60 s. Any bot spraying
    the advertised hostname would lock the owner out of the UI that trades the
    paper books and stops the stack, which is exactly the denial of service the
    design's short global penalty exists to avoid.

    So when -- and only when -- the request carries ``X-Edge``, the LAST entry
    of ``X-Forwarded-For`` is used. Caddy sets ``X-Edge`` with ``header_up``,
    which REPLACES any client-supplied value, so its presence is evidence the
    request came through our proxy; and Caddy APPENDS the peer it observed to
    ``X-Forwarded-For``, so the last entry is the one hop we wrote ourselves. A
    client-supplied prefix can lengthen that list but cannot change its tail.

    With no edge header the peer is used unchanged, which is the direct
    (loopback or Tailscale) case. If the edge is ever fronted without
    ``X-Forwarded-For`` this degrades to the peer -- one bucket, the safe-but-
    blunt behaviour -- rather than trusting a header nobody wrote.
    """
    peer = request.client.host if request.client else ""
    if request.headers.get(auth_middleware.EDGE_HEADER) is not None:
        hops = [h.strip() for h in
                request.headers.get("x-forwarded-for", "").split(",") if h.strip()]
        if hops:
            return hops[-1]
    return peer or "unknown"


def _login_response(*, next_path: str, error: str | None) -> HTMLResponse:
    """The login document, always with a FRESH form token.

    Re-rendering after a failure with the token that was just submitted would
    make the second attempt fail for the wrong reason -- the token is single-use
    only in the sense that it expires, but a re-render that happens near the
    five-minute edge would hand back one about to die. Minting per render costs
    an HMAC.

    ``no-store`` because the document carries a per-visitor token, and because a
    cached login page served to the next visitor is a stale token plus a
    confusing screen.
    """
    return HTMLResponse(
        login_page.render_form(next_path=next_path, error=error,
                               form_token=login_page.issue_form_token(),
                               push=login_push.configured()),
        headers={"cache-control": "no-store"})


# ── approving a sign-in from the phone (login_push) ──────────────────────────
# The waiting browser holds only the PENDING id, in this cookie; the push holds
# only the APPROVAL id. The waiting page lives under /login (open), the approve
# page at APPROVE_ROUTE behind the gate, so the gate's open list is unchanged.
PENDING_COOKIE = "ns_pending"
APPROVE_ROUTE = login_push.APPROVE_PATH
PUSH_REFUSED = "Not approved. Sign in again, or use your authenticator code."
PUSH_NOT_SENT = "The push could not be sent; use your authenticator code."
_APPROVE_ENDED = "This sign-in request has ended."
_WAIT_REFRESH_SEC = 2


def _signed_in_response(target: str, *, keep: bool) -> Response:
    """303 to ``target`` carrying a fresh session (and, with ``keep``, the
    30-day kind plus the remember cookie), or the form again when the store
    cannot mint one. The one place a session cookie is set after a sign-in,
    whether the second factor was the code or the phone."""
    # Only when asked. An unchecked box submits no field at all, so presence is
    # the test -- and a device already trusted does NOT silently renew: the user
    # ticks the box again, which is the one moment they are choosing to leave a
    # 30-day credential on this machine. Ticked, the SESSION itself lasts the 30
    # days too (the owner's ask, 2026-10-17: "keep me signed in" must mean no
    # password for 30 days), and the remember cookie still waives the code.
    if keep:
        session = login_page.issue_trusted_session_token()
        session_age = auth.TRUSTED_SESSION_MAX_AGE_SEC
    else:
        session = login_page.issue_session_token()
        session_age = auth.SESSION_MAX_AGE_SEC
    if not session:
        # The store went unreadable between the attempt and here. Refuse rather
        # than redirect to a page the gate will bounce straight back.
        return _login_response(next_path=target, error=login_page.GENERIC_FAILURE)

    response = RedirectResponse(url=target, status_code=303)
    _set_auth_cookie(response, auth_middleware.SESSION_COOKIE, session,
                     session_age)
    if keep:
        remember = login_page.issue_remember_token()
        if remember:
            _set_auth_cookie(response, auth_middleware.REMEMBER_COOKIE, remember,
                             auth.REMEMBER_MAX_AGE_SEC)
    return response


def _waiting_page(p) -> HTMLResponse:
    body = (f'    <p class="number">{p.number}</p>\n'
            '    <p class="note">Your phone has a sign-in request. Tap this '
            'number there, then Approve. This page signs in by itself.</p>\n'
            f'    <p class="note"><a href="{login_page.ROUTE}?cancel=1">'
            'Type the authenticator code instead</a></p>')
    return HTMLResponse(
        login_page.render_card(title="Approve on your phone",
                               eyebrow="Waiting for your phone", body_html=body,
                               refresh_sec=_WAIT_REFRESH_SEC),
        headers={"cache-control": "no-store"})


def _without_pending(response: Response) -> Response:
    _clear_auth_cookie(response, PENDING_COOKIE)
    return response


@app.get(login_page.ROUTE)
def _login_form(request: Request, next: str | None = None,   # noqa: A002 - the query param's name
                cancel: str | None = None):
    """The form; or, for a browser waiting on the phone, the waiting page, the
    collected session, or the reason it ended."""
    pending_id = request.cookies.get(PENDING_COOKIE)
    if not pending_id:
        return _login_response(next_path=login_target(next), error=None)
    if cancel is not None:
        login_push.STORE.drop(pending_id)
        return _without_pending(_login_response(next_path=login_target(next),
                                                error=None))
    approved = login_push.STORE.collect(pending_id)
    if approved is not None:
        login_page.record_success(approved.client)
        logging.getLogger(__name__).info(
            "Sign-in accepted for %s, approved on the phone", approved.client)
        return _without_pending(_signed_in_response(approved.next_path,
                                                    keep=approved.keep))
    waiting = login_push.STORE.by_pending(pending_id)
    if waiting is not None:
        return _waiting_page(waiting)
    return _without_pending(_login_response(next_path=login_target(next),
                                            error=PUSH_REFUSED))


@app.post(login_page.ROUTE)
async def _login_submit(request: Request):
    """One sign-in attempt, then a cookie or the same form again.

    Everything that decides the outcome lives in ``login_page.attempt`` -- the
    lockout, the form token, Argon2, TOTP, the counter persist, and their order.
    This route reads the form, names the client, and turns the boolean into HTTP.

    The form parse is guarded: content type and body are attacker-controlled on
    a public endpoint, where an exception is a 500 rather than a refusal. An
    unparseable body is treated as an empty form, which fails the form-token
    check and is recorded as a failure like any other -- a blind POST must not
    be a cheaper way to reach us than a well-formed one.
    """
    # Size first, parse second: an oversized or unsized body is never handed to
    # the form parser. It is an empty form, and fails like any other attempt.
    form = {}
    if login_page.body_within_limit(request.headers):
        try:
            form = await request.form()
        except Exception:   # noqa: BLE001 - any malformed body is just "no fields"
            form = {}

    target = login_target(form.get(login_page.FIELD_NEXT))
    result = login_page.attempt(
        password=str(form.get(login_page.FIELD_PASSWORD) or ""),
        code=form.get(login_page.FIELD_CODE),
        client=_client_ip(request),
        form_token=form.get(login_page.FIELD_FORM_TOKEN),
        # Read even when the box is not ticked: an already-trusted device must
        # keep skipping the code without re-ticking it every time.
        remember_token=request.cookies.get(auth_middleware.REMEMBER_COOKIE),
    )
    keep = form.get(login_page.FIELD_REMEMBER) is not None
    if result.pending:
        # The password verified and no code was typed: the phone approves.
        pending = login_push.STORE.create(client=_client_ip(request), keep=keep,
                                          next_path=target)
        sent = await run.io_bound(login_push.publish, pending,
                                  app_url=f"https://{APP_HOST}")
        if not sent:
            login_push.STORE.drop(pending.pending_id)
            return _login_response(next_path=target, error=PUSH_NOT_SENT)
        response = RedirectResponse(url=login_page.ROUTE, status_code=303)
        _set_auth_cookie(response, PENDING_COOKIE, pending.pending_id,
                         login_push.ttl_sec())
        return response
    if not result.ok:
        # 200, not 401. RFC 9110 requires a 401 to carry WWW-Authenticate, and
        # sending one would put a browser's own credential dialog in front of
        # this form. The page IS the answer.
        return _login_response(next_path=target, error=result.message)
    return _signed_in_response(target, keep=keep)


def _approve_card(body: str) -> HTMLResponse:
    return HTMLResponse(
        login_page.render_card(title="Sign-in request",
                               eyebrow="Approve from this phone", body_html=body),
        headers={"cache-control": "no-store"})


def _ended_card() -> HTMLResponse:
    return _approve_card(f'    <p class="note">{_APPROVE_ENDED}</p>')


def _approval_number(raw) -> int | None:
    try:
        n = int(str(raw).strip())
    except (TypeError, ValueError):
        return None
    return n if 10 <= n <= 99 else None


@app.get(APPROVE_ROUTE)
def _approve_form(a: str | None = None, n: str | None = None):
    """The page a push's number opens on the owner's phone. GATED: a browser
    without a signed-in session is sent to /login by the gate, so a push read
    by someone else approves nothing."""
    p = login_push.STORE.by_approval(a)
    number = _approval_number(n)
    if p is None or number is None:
        return _ended_card()
    esc = html.escape
    body = (f'    <p class="note">A sign-in from {esc(p.client, quote=True)} is '
            'waiting. Approve the one showing</p>\n'
            f'    <p class="number">{number}</p>\n'
            f'    <form method="post" action="{APPROVE_ROUTE}">\n'
            f'      <input type="hidden" name="a" value="{esc(p.approval_id, quote=True)}">\n'
            f'      <input type="hidden" name="n" value="{number}">\n'
            f'      <input type="hidden" name="c" value="{esc(p.confirm_id, quote=True)}">\n'
            f'      <input type="hidden" name="{login_page.FIELD_FORM_TOKEN}" '
            f'value="{esc(login_page.issue_form_token() or "", quote=True)}">\n'
            '      <button type="submit" name="decision" value="approve">Approve</button>\n'
            '      <button type="submit" name="decision" value="deny" '
            'class="secondary">Not me</button>\n'
            '    </form>')
    return _approve_card(body)


@app.post(APPROVE_ROUTE)
async def _approve_submit(request: Request):
    """Approve or refuse from the signed-in phone. Not counted by the sign-in
    lockout: only a signed-in session reaches it."""
    form = {}
    if login_page.body_within_limit(request.headers):
        try:
            form = await request.form()
        except Exception:   # noqa: BLE001 - any malformed body is just "no fields"
            form = {}
    if not login_page.form_token_ok(form.get(login_page.FIELD_FORM_TOKEN)):
        return _ended_card()
    waiting = login_push.STORE.by_approval(form.get("a"))
    outcome = login_push.STORE.answer(form.get("a"), _approval_number(form.get("n")),
                                      form.get("decision") == "approve",
                                      confirm_id=form.get("c"))
    if outcome == "approved":
        return _approve_card('    <p class="note">Approved. The other screen '
                             'signs in within a few seconds.</p>')
    if outcome == "refused":
        # Only a correct password creates an approval: a refusal from the
        # owner's phone means someone else knows the password.
        logging.getLogger(__name__).warning(
            "A sign-in from %s with the correct password was refused on the "
            "phone (Not me or a wrong number): the password may be known to "
            "someone else", waiting.client if waiting else "an unknown address")
        return _approve_card('    <p class="note">Not approved. That sign-in has '
                             'been stopped.</p>')
    return _ended_card()


@app.get(login_page.LOGOUT_ROUTE)
def _logout():
    """Drop both cookies and go back to the form.

    BOTH, and the remember cookie is the one that matters: clearing only the
    session would leave a device that still skips the second factor, so "sign
    out" on a borrowed machine would mean less than it says. What it cannot do
    is reach the other devices -- the tokens are stateless by design, and
    "sign out everywhere" is an epoch bump in the credentials file.
    """
    response = RedirectResponse(url=login_page.ROUTE, status_code=303)
    _clear_auth_cookie(response, auth_middleware.SESSION_COOKIE)
    _clear_auth_cookie(response, auth_middleware.REMEMBER_COOKIE)
    return response


# The Symbol Snapshot board (/symbol/board and /symbol/board/data): a raw
# document and its JSON, behind the same gate as every route here.
import snapshot_routes  # noqa: E402

snapshot_routes.register(app, base="/symbol", public=False)


@app.get("/options/explain")
def _serve_explain():
    """Serve the latest Gamma Explain infographic as a raw standalone page.

    Reads straight from the Redis bus cache (written by options_svc) and returns
    a raw HTMLResponse so the document's own <style>/fonts apply — NiceGUI's
    ``ui.html`` would strip them. Opened in a new browser tab from the Gamma page.
    """
    import bus_client
    return HTMLResponse(explain_html(bus_client.read("options:gamma_explain")))


_ANALYZE_EMPTY = (
    "<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"utf-8\">"
    "<title>Gamma Analysis</title></head>"
    "<body style=\"font-family:system-ui,sans-serif;background:#0c0f15;color:#e9edf3;padding:40px;\">"
    "<h3>No Gamma analysis generated yet</h3>"
    "<p>Open the Gamma page and click <b>Analyze</b> first.</p></body></html>")


def analyze_html(payload):
    """Standalone analysis HTML from the cached gamma_analyze payload (or a
    friendly placeholder)."""
    html = (payload or {}).get("html")
    return html if isinstance(html, str) and html.strip() else _ANALYZE_EMPTY


# Scheduled-briefing views (one per daily slot), kept separate from the ad-hoc
# ``options:gamma_analyze`` key so a scheduled run never auto-opens a tab. Mirror of
# handlers.CACHE_GAMMA_ANALYZE_SCHED (Tier-1 can't import the service, so the view
# names are listed here). ``/options/analyze?slot=<slot>`` serves the matching one;
# no/unknown slot → the ad-hoc Analyze result.
_ANALYZE_SLOT_VIEWS = {
    "premarket": "options:gamma_analyze_premarket",
    "open": "options:gamma_analyze_open",
    "midday": "options:gamma_analyze_midday",
    "close": "options:gamma_analyze_close",
}


def analyze_view_for(slot):
    """Bus view name for a scheduled ``slot``, or the ad-hoc view for None/unknown."""
    return _ANALYZE_SLOT_VIEWS.get(slot, "options:gamma_analyze")


@app.get("/options/analyze")
def _serve_analyze(slot: str = None):
    """Serve a Gamma Analysis (Claude-written) as a raw standalone page.

    Mirrors ``_serve_explain``: reads the Redis bus cache written by options_svc and
    returns a raw HTMLResponse so the document's own <style> applies. With no ``slot``
    it serves the ad-hoc Analyze result (``gamma_analyze`` command); ``?slot=premarket
    |open|midday|close`` serves that day's auto-generated briefing. Opened in a new
    browser tab from the Gamma page.
    """
    import bus_client
    return HTMLResponse(analyze_html(bus_client.read(analyze_view_for(slot))))


@app.get("/options/gamma-history")
def _serve_gamma_history():
    """Serve the latest on-demand regenerated Gamma briefing HISTORY report.

    The Gamma page's history picker enqueues a ``gamma_history`` command (date +
    optional slot); options_svc rebuilds the HTML from the stored structured
    analysis and caches it here. Raw HTMLResponse so the doc's own <style> applies.
    """
    import bus_client
    return HTMLResponse(analyze_html(bus_client.read("options:gamma_history")))


# ── EquityDeepDive (Trade Analyzer) — Deep Dive report + AI Query serve routes ──
_DEEPDIVE_EMPTY = (
    "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><title>Deep Dive</title></head>"
    "<body style='font-family:system-ui,sans-serif;background:#0c0f15;color:#e9edf3;padding:40px'>"
    "<h3>No Deep Dive generated yet</h3><p>Open the Trade Analyzer, enter a symbol, and click "
    "<b>Deep Dive</b>.</p></body></html>")


def deepdive_html(payload):
    """Standalone deep-dive report HTML from the cached payload (or a placeholder)."""
    html = (payload or {}).get("html")
    return html if isinstance(html, str) and html.strip() else _DEEPDIVE_EMPTY


def deepdive_query_html(payload):
    """Wrap the cached chat-prompt markdown in a dark, copyable page (read-only
    textarea + Copy button) so the user can paste it straight into a chat."""
    import html as _h
    md = (payload or {}).get("markdown")
    sym = (payload or {}).get("symbol", "")
    if not (isinstance(md, str) and md.strip()):
        return ("<!DOCTYPE html><html><head><meta charset='utf-8'><title>AI Query</title></head>"
                "<body style='font-family:system-ui;background:#0c0f15;color:#e9edf3;padding:40px'>"
                "<h3>No query generated yet</h3><p>Click <b>AI Query</b> on the Trade Analyzer.</p>"
                "</body></html>")
    esc = _h.escape(md)
    return (
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>"
        f"<title>AI Query — {_h.escape(sym)}</title>"
        "<style>body{font-family:system-ui,sans-serif;background:#0c0f15;color:#e9edf3;margin:0;padding:24px}"
        "h3{margin:0 0 12px}button{background:#2563eb;color:#fff;border:0;border-radius:8px;"
        "padding:10px 16px;font-weight:600;cursor:pointer}button:hover{background:#1d4fd1}"
        "textarea{width:100%;height:75vh;margin-top:12px;background:#101a30;color:#e7edf8;"
        "border:1px solid #243353;border-radius:8px;padding:12px;font-family:ui-monospace,monospace;"
        "font-size:12px;box-sizing:border-box}</style></head><body>"
        f"<h3>AI Query — {_h.escape(sym)} "
        "<button onclick=\"navigator.clipboard.writeText(document.getElementById('q').value)."
        "then(()=>{this.textContent='Copied!';setTimeout(()=>this.textContent='Copy',1200)})\">Copy</button></h3>"
        f"<textarea id='q' readonly>{esc}</textarea></body></html>")


@app.get("/trade/deepdive")
def _serve_deepdive():
    """Serve the latest Deep Dive report as a raw standalone page (its own <style>
    applies). Opened in a new browser tab from the Trade page."""
    import bus_client
    return HTMLResponse(deepdive_html(bus_client.read("trade:deepdive")))


@app.get("/trade/deepdive-query")
def _serve_deepdive_query():
    """Serve the latest AI Query as a copyable page. Opened in a new tab."""
    import bus_client
    return HTMLResponse(deepdive_query_html(bus_client.read("trade:deepdive_query")))


@app.get("/eod/file")
def _serve_eod_file(date: str, which: str = "summary"):
    """Serve an archived EOD report file (summary.html / detail.html) raw, so its
    own <style> applies — NiceGUI's ``ui.html`` would strip it."""
    import re
    from pathlib import Path

    from pages import eod
    if which not in ("summary", "detail") or not re.match(r"^\d{4}-\d{2}-\d{2}$", date):
        return HTMLResponse("<h1>Not found</h1>", status_code=404)
    path = Path(eod.ARCHIVE_ROOT) / date / f"{which}.html"
    if not path.is_file():
        return HTMLResponse(
            "<h1>No report for that date — click Generate first.</h1>",
            status_code=404)
    return HTMLResponse(path.read_text(encoding="utf-8"))


@app.get("/eod/weekly/file")
def _serve_weekly_file(week: str = ""):
    """Serve an archived weekly idea review raw, so its own <style> applies.
    ``week`` must be ``YYYY-Www``; ``pages.idea_review.report_file`` checks the
    shape before anything on disk is touched."""
    from pages import idea_review
    path = idea_review.report_file(week)
    if path is None:
        return HTMLResponse("<h1>No review for that week.</h1>", status_code=404)
    return HTMLResponse(path.read_text(encoding="utf-8"))


@app.get("/manuals/file")
def _serve_manual(name: str):
    """Serve a generated online manual (self-contained HTML) raw, so its own
    embedded <style> applies — NiceGUI's ``ui.html`` would strip it. ``name`` is a
    whitelist key into ``pages.manuals.MANUALS`` (no path traversal)."""
    from pages import manuals
    entry = manuals.MANUALS.get(name)
    if entry is None:
        return HTMLResponse("<h1>Unknown manual</h1>", status_code=404)
    path = _REPO_ROOT / "docs" / "manuals" / entry["file"]
    if not path.is_file():
        return HTMLResponse(
            "<h1>Manual not built yet — run docs/manuals/build_docs.py.</h1>",
            status_code=404)
    return HTMLResponse(path.read_text(encoding="utf-8"))


# The Blog page's preview. A draft's document says ``../fonts/<name>`` for its
# typefaces, which from ``/blog/preview/<id>/entry.html`` resolves to
# ``/blog/preview/fonts/<name>`` - that is why the two routes have exactly these
# paths. Both are thin wrappers: ``pages.blog`` validates the id or the name
# BEFORE anything on disk is touched, and both sit behind the login like every
# route here (``auth_middleware.AuthGate`` is default-deny). Neither exists in
# the public process: ``live_main`` never imports this module.
_BLOG_NOT_FOUND = "Not found"


def _blog_not_found():
    return Response(_BLOG_NOT_FOUND, status_code=404, media_type="text/plain",
                    headers={"Cache-Control": "no-store"})


# Registered FIRST: it is the more specific of the two.
@app.get("/blog/preview/fonts/{name}")
def _serve_blog_preview_font(name: str):
    """A typeface a previewed draft asks for. Named by a hash of its content,
    and served only when the file still has that content."""
    import repo_paths
    from pages import blog
    data = blog.preview_font(name, repo_paths.BLOG_DATA)
    if data is None:
        return _blog_not_found()
    return Response(data, media_type="font/woff2",
                    headers={"Cache-Control": "private, max-age=3600",
                             "X-Content-Type-Options": "nosniff"})


@app.get("/blog/preview/{draft_id}/entry.html")
def _serve_blog_preview(draft_id: str):
    """A waiting draft's cleaned document, raw, under the policy the public
    site sends with a published entry: no script runs, even opened in a tab of
    its own. Only a draft the drafts view lists is served, and only the file
    whose digest that view records."""
    import repo_paths
    from pages import blog
    from shared import blog_inbox
    data = blog.preview_document(draft_id, bus_client.read(blog_inbox.VIEW_DRAFTS),
                                 repo_paths.BLOG_DATA)
    if data is None:
        return _blog_not_found()
    return Response(data, media_type="text/html; charset=utf-8",
                    headers={"Content-Security-Policy": blog_inbox.ENTRY_CSP,
                             "Cache-Control": "no-store",
                             "X-Content-Type-Options": "nosniff"})


# The Social Cards page's card images. ``pages.social_cards.serve`` is the whole
# decision: a key a LISTED card carries, a format of png / jpg, and a file that
# card names under the site folder; anything else is a 404. Behind the login like
# every route here, and never registered in the public process.
@app.get("/social/card/{key}/{fmt}")
def _serve_social_card(key: str, fmt: str, request: Request):
    import repo_paths
    from pages import social_cards
    from shared import social_cards as cards
    found = social_cards.serve(
        key, fmt, request.query_params.get("download") == "1",
        [bus_client.read(view) for view in cards.VIEWS], repo_paths.SITE_ROOT)
    if found is None:
        return _blog_not_found()
    data, media_type, disposition = found
    headers = {"Cache-Control": "private, max-age=60", "X-Content-Type-Options": "nosniff"}
    if disposition:
        headers["Content-Disposition"] = disposition
    return Response(data, media_type=media_type, headers=headers)


# Options scanning + auto-scan now live in services/options_svc (Tier 2): the
# service owns the engine and the 08:00–15:15 CT schedule, writes results to the
# Redis bus, and the GUI reads the cache + enqueues rescan commands. Sentiment
# refresh likewise lives in services/sentiment_svc.



# ── Browser-tab title + per-page favicon color ──────────────────────────────
# Each page's BROWSER TAB shows the selected menu-item name (derived from the nav
# lists above, so it never drifts) and a DISTINCT colored favicon, so several open
# tabs are tellable-apart at a glance. Applied per page in ``_layout`` via
# ``ui.page_title`` + a tiny colored-square SVG ``<link rel=icon>``.

# One distinct color per route (the favicon fill). Material hues, all visually apart.
_TAB_COLOR = {
    "/desk": "#f5c542",                   # Desk — gold, the landing page
    # Orchid: hue 315, the widest gap left in this map's hue circle (Flow
    # Alerts' magenta at 291 and Strategy Finder's pink at 340).
    "/symbol": "#e64fc0",                 # Symbol — orchid
    "/options/scanner": "#42a5f5",        # Market Scanner — blue
    "/options/matrix": "#4dd0e1",         # Opportunity Board — cyan
    "/options/flow": "#d500f9",           # Flow Alerts — magenta
    # Chartreuse: hue 105, the midpoint of the widest gap left in this map's hue
    # circle (Momentum's light green at 88 and Paper Ledger's green at 123).
    "/options/scalp": "#79d85a",          # Opening Scalp — chartreuse
    "/news": "#ff7043",                   # Market News · Headlines — deep orange
    # Violet: hue 275, the widest gap left in this map's hue circle (Dealer
    # Positioning's deep purple at 262 and Captured Signals / Flow Alerts at 291).
    "/news/x": "#bb5cff",                 # Market News · X Feed — violet
    "/options/paper": "#66bb6a",          # Paper Ledger — green
    "/options/captured": "#ab47bc",       # Captured Signals — purple
    "/options/portfolio": "#26a69a",      # Paper Account — teal
    "/options/calculator": "#ffa726",     # Calculator — amber
    "/options/swing": "#ec407a",          # Strategy Finder — pink
    # Emerald: hue 147, the widest gap left in this map's hue circle (the next
    # neighbours are Paper Ledger's 123 and Paper Account's 172). A route with no
    # entry here silently inherits the Market Scanner's blue.
    "/options/income": "#3dd983",         # Income Window — emerald
    # Periwinkle: hue 249, the midpoint of the widest gap left in the Options
    # strip's hue circle (Market Scanner's 207 and Captured Signals' 291).
    "/options/shares": "#7c6ff0",         # Shares — periwinkle
    "/options/gamma": "#7e57c2",          # Dealer Positioning — deep purple
    "/options/net-premium-flow": "#14b8a6",  # Net Premium & Flow — the icon's teal
    "/options/simulator": "#29b6f6",      # Simulator — light blue
    "/options/expected-move": "#ffca28",  # Expected Move — yellow
    "/options/rescue": "#ef5350",         # Rescue — red
    "/sentiment": "#5c6bc0",              # Sentiment — indigo
    "/sentiment/bullbear": "#651fff",     # Bull / Bear Map — violet
    "/sentiment/sectors": "#7986cb",      # Sector & Industry — indigo light
    "/sentiment/rotation": "#8d6e63",     # Sector Rotation — brown
    "/sentiment/rrg": "#a1887f",          # RRG — brown light
    "/sentiment/momentum": "#9ccc65",     # Momentum — light green
    "/market": "#00bfa5",                # Market Dashboard — teal-green
    "/trade": "#26c6da",                 # Trade — cyan
    "/portfolio": "#9ccc65",             # Portfolio — light green
    "/eod": "#78909c",                   # EOD Report — blue grey
    "/send-order": "#66bb6a",            # Send Live Order — the Ledger's green
    "/live-orders": "#66bb6a",           # Today's Live Orders — the same green
    "/social": "#1d9bf0",                # Social Cards — X blue
    "/model-health": "#ab47bc",          # Model Health — purple
    # Parchment: a pale, low-saturation tan. Every other colour in this map is
    # a saturated Material hue or a blue grey, so a paper colour is the one
    # ground left that reads as its own tab at 16px.
    "/blog": "#d9c7a3",                  # Blog — parchment
    "/status": "#d4e157",                # System Status — lime
    "/settings": "#90a4ae",              # Settings — blue grey light
    "/terminate": "#b71c1c",             # Stop All Services — dark red
    "/manuals": "#4db6ac",               # User Manuals — teal
}


_FAVICON_INK_DARK = "#10131f"
_FAVICON_INK_LIGHT = "#f2f4fb"


def _relative_luminance(color: str) -> float:
    """WCAG relative luminance of ``#rrggbb``. Raises on anything else."""
    ch = []
    for i in (1, 3, 5):
        v = int(color[i:i + 2], 16) / 255
        ch.append(v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4)
    return 0.2126 * ch[0] + 0.7152 * ch[1] + 0.0722 * ch[2]


def _contrast_ratio(a: str, b: str) -> float:
    """WCAG contrast between two ``#rrggbb`` colours, 1.0 … 21.0."""
    hi, lo = sorted((_relative_luminance(a), _relative_luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def _favicon_ink(color: str) -> str:
    """The mark's colour against a ``color`` ground — whichever of the two inks
    actually contrasts more, measured, not guessed.

    ⚠ THIS WAS A LUMINANCE THRESHOLD AND THE THRESHOLD WAS WRONG. At `> 140` the
    route palette had two failures — `/driver` (since removed) `#ff7043` at 2.50:1 and
    `/options/portfolio` `#26a69a` at 2.73:1, both mid-tones handed the light ink
    when the dark one read better. Retuning to 110 fixed those two and would have
    stayed right only until the next route was added: a threshold encodes a guess
    about a palette that grows.

    Picking the better of two by actual WCAG contrast cannot be defeated by a new
    colour, because the best of two is the best of two. What a new colour CAN do
    is be so mid-grey that neither ink clears 3:1 — which is a real warning, and
    is why ``test_the_favicon_ink_is_legible_on_every_route_colour`` asserts the
    ratio rather than the branch.

    Falls back to the light ink on anything unparseable: chrome must never break
    a page render, and the grounds are mostly mid-to-dark.
    """
    try:
        return max((_FAVICON_INK_DARK, _FAVICON_INK_LIGHT),
                   key=lambda ink: _contrast_ratio(ink, color))
    except (ValueError, IndexError, TypeError):
        return _FAVICON_INK_LIGHT


def _favicon_uri(color: str) -> str:
    """THE FLIP on a rounded square of ``color``, as an SVG data URI.

    The per-route colour is the GROUND, not the mark, and that split is the whole
    design. The colour exists so a trader with a dozen tabs open can tell them
    apart at 16px, and only a full-bleed field does that — a thin tinted rule on
    a dark square would make every tab look identical. The mark rides on top in
    one ink, so every tab is recognisably NeuralStrike *and* still its own route.

    ⚠ The geometry is the SMALL optical variant, matching
    ``deploy/site/assets/favicon.svg`` — heavier strokes so the rule survives a
    device pixel at 16px. The large drawing's 2.5-unit rule renders at 0.6px here
    and disappears, taking the level, and with it the meaning, out of the mark.
    ⚠ **This must reach the browser through ``@ui.page(favicon=…)``, never
    through ``ui.add_head_html``**, and that distinction is the whole reason the
    tab was wrong for a day. NiceGUI's template emits its OWN
    ``<link rel="shortcut icon" href="/_nicegui/…/favicon.ico">`` at line 11 and
    renders ``head_html`` at line 46, so an injected link is a SECOND, later
    icon competing with the framework's — and the browser took NiceGUI's. The
    markup was never malformed; verified by decoding the emitted data URI back
    to valid XML. It simply lost.

    ``favicon=`` REPLACES that line-11 link instead of arguing with it, so
    exactly one icon is declared and there is nothing for a browser to prefer.
    ``_page`` below is what applies it, so no route can be registered without
    one."""
    from urllib.parse import quote
    ink = _favicon_ink(color)
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
        f'<rect width="64" height="64" rx="14" fill="{color}"/>'
        f'<rect x="10" y="30" width="44" height="4" rx="2" fill="{ink}"/>'
        f'<path d="M22 12 L32 23.5 L42 12" fill="none" stroke="{ink}"'
        ' stroke-width="6" stroke-linecap="round" stroke-linejoin="round"/>'
        f'<path d="M22 52 L32 41 L42 52" fill="none" stroke="{ink}"'
        ' stroke-width="7.5" stroke-linecap="round" stroke-linejoin="round"/>'
        '</svg>')
    return f"data:image/svg+xml,{quote(svg)}"


def _page(route: str, **kwargs):
    """``@ui.page`` for this app: the route's own favicon, applied once.

    Every page goes through here rather than calling ``ui.page`` directly, so a
    new route CANNOT be registered without a tab icon — which is how the mark
    would otherwise drift back out of the browser tab one page at a time.

    A route with no ``_TAB_COLOR`` entry inherits the Market Scanner's blue, the
    same fallback the colour map has always documented.
    """
    return ui.page(route, favicon=_favicon_uri(_TAB_COLOR.get(route, "#42a5f5")),
                   **kwargs)

# Single-user nav-badge state. _NAV_BADGES holds route->count; _ALERT_STATE
# tracks what's been acknowledged/alerted so we badge/chime only on genuinely
# new items. _badge_refs maps route->badge element (on the top tab strip + the
# flat drawer links); _group_badge_refs maps group label->(badge, member paths)
# for the drawer group items (badge = sum of member counts).
_NAV_BADGES: dict[str, int] = {}
# Version-gated payload memos for the 2 s watcher. `options:scan` (148 KB) and
# `options:flow_alerts` (90 KB) were read+parsed on EVERY tick per open tab —
# ~43,200 ticks/day x 237 KB is ~10 GB/day/tab for views that change a handful of
# times an hour. read_gated pays a tiny :ver probe instead (2026-08-20).
_WATCH_SCAN_MEMO: dict = {}
_WATCH_FLOW_MEMO: dict = {}


_ALERT_STATE: dict = {
    "acked_scan": set(), "alerted": set(), "alerted_init": None,
    # Captured badge: the SET of acknowledged captured signal ids (not a version),
    # plus a version-gated cache of the current ids so the badge fires on a
    # genuinely new capture rather than on every reprice-republish. captured_keys is
    # recomputed only when captured_keys_ver moves (the cheap :ver probe gates the
    # payload deserialize). captured_acked starts as None = "not seeded yet": the
    # first published view after a start is taken as already seen, because a
    # restart (every promote) would otherwise forget the acknowledgement and show
    # the badge for signals that were open before it.
    "captured_acked": None, "captured_keys": set(), "captured_keys_ver": None,
    "rescue_seen": None,
    # Health/staleness (R4b/R8): the set of currently stale/down component keys
    # already alerted, so we chime only on transition INTO bad (fire-on-transition,
    # clear-on-heal). Seeded on the first tick so a service that's already stale/down
    # at launch doesn't chime immediately.
    "health_alerted": set(), "health_init": None,
    # Options-flow alerts (put/call premium crossover + unusual activity): the set
    # of alert ids already surfaced, so each fires once. Seeded on the first tick so
    # a page load doesn't replay the day's backlog.
    "flow_acked": set(), "flow_init": None,
}
_badge_refs: dict = {}
_group_badge_refs: dict = {}

# Drawer notification dots (2026-08-16). The RAIL shows counts nowhere — a number
# is unreadable at 68px and was overlapping the icon — so a drawer row signals
# "something here" with a plain red dot and the exact count stays on the tab
# strip, which is where you go to act on it. Two dots per row, one per drawer
# state (see _alert_dot): a corner dot while collapsed, a right-aligned dot once
# the labels are visible. Keyed by route / group label, exactly like the badge
# refs above, and driven from the same _NAV_BADGES numbers.
_alert_refs: dict = {}
_group_alert_refs: dict = {}

# Footer status-card state + element refs, in the same shape as the badge pair
# above: _STATUS_CARD is what the (off-thread) watcher computes, _status_refs is
# what the UI-thread tick writes it into. Seeded "unknown" so the very first
# paint — before any probe has run — cannot claim a live feed.
_STATUS_CARD: dict = {"tone": "unknown", "title": "Data feed unknown",
                      "detail": "no probe yet", "count": 0}
_status_refs: dict = {}

# ── Health / staleness surfacing (R4b / R8) ──────────────────────────────────
# Representative SCHEDULED cache views (mirrors the scheduled rows of
# status.py:_FRESHNESS) — a view older than alerts.STALE_AFTER_SEC means the
# owning service is up-but-wedged (or gone). On-demand views (trade) are
# excluded: they're expected to be old.
_HEALTH_VIEWS = [
    "sentiment:composite",
    "options:scan",
    "options:gex_status",
    "portfolio:positions",
]

# Tier-2 services probed by a lightweight /health GET. Throttled (see
# _HEALTH_PROBE_INTERVAL_SEC) so we do NOT probe all services every 2s tick.
_HEALTH_SERVICES = list(SERVICE_URLS.keys())
_HEALTH_PROBE_INTERVAL_SEC = 30.0
_HEALTH_HTTP_TIMEOUT = 2.0
# Last successful service-health probe result + when (monotonic). Reused between
# probes so the 2s watcher only pays the HTTP fan-out every ~30s.
_svc_health_cache: dict = {"data": {}, "ts": 0.0, "latency_ms": None}

# Log-once memo for a bus (Memurai) outage: True once "bus down" has been logged,
# reset when the bus recovers so a later outage logs again. Prevents a full
# traceback every 2s on every open page when Memurai is down (R9).
_bus_outage: dict = {"logged": False}
_LOG = logging.getLogger("webgui.watcher")


def _probe_services_health(now_mono: float) -> dict:
    """Throttled Tier-2 /health probe → ``{service: up_bool_or_None}``.

    Runs the HTTP fan-out at most once per ``_HEALTH_PROBE_INTERVAL_SEC``; between
    probes it returns the cached result (so a 2s watcher tick is cheap and does NOT
    hit all five services). ``None`` for a service means "couldn't determine" and is
    treated as healthy by the pure alert logic (no false alarm). Never raises.
    """
    if (not _svc_health_cache["data"]
            or now_mono - _svc_health_cache["ts"] >= _HEALTH_PROBE_INTERVAL_SEC):
        import requests  # local import — keep module load light
        out: dict = {}
        took: list = []
        for svc in _HEALTH_SERVICES:
            url = SERVICE_URLS.get(svc)
            if not url:
                out[svc] = None
                continue
            t0 = _time.monotonic()
            try:
                r = requests.get(f"{url}/health", timeout=_HEALTH_HTTP_TIMEOUT)
                out[svc] = (r.status_code == 200 and r.json().get("up") is True)
                # Time only the calls that ANSWERED: a timed-out service
                # contributes _HEALTH_HTTP_TIMEOUT and would drag the reported
                # latency to a number describing the failure, not the feed. That
                # a service is down is the count badge's job to say.
                if out[svc]:
                    took.append((_time.monotonic() - t0) * 1000.0)
            except Exception:  # noqa: BLE001 — a probe must never raise
                out[svc] = False
        _svc_health_cache["data"] = out
        _svc_health_cache["latency_ms"] = (sum(took) / len(took)) if took else None
        _svc_health_cache["ts"] = now_mono
    return dict(_svc_health_cache["data"])


# One tone per state; swapped with .classes(remove=…, add=…) so repeated repaints
# can't stack conflicting colours (the documented reactive-recolour idiom).
_STATUS_TONE_CLASSES = "nav-status-live nav-status-warn nav-status-unknown"


def status_card_facts(health, unhealthy_n, latency_ms=None):
    """``{tone, title, detail, count}`` for the drawer's footer status card — PURE.

    * ``health`` — ``_probe_services_health``'s ``{service: up|None}``.
    * ``unhealthy_n`` — the count already driving ``_NAV_BADGES["/status"]``, so
      the card and the System Status badge are the SAME number by construction
      and cannot drift apart.
    * ``latency_ms`` — the mean round-trip of the services that ANSWERED the last
      probe (see ``_probe_services_health``), or None.

    An empty/missing ``health`` map means the probe has not run or could not run,
    and that renders as **unknown** — never "live". A defensive default that
    reads as a confident measurement is the exact failure this app has been
    bitten by before; a status card claiming a live feed over no data would be a
    new instance of it.
    """
    if not health:
        return {"tone": "unknown", "title": "Data feed unknown",
                "detail": "no probe yet", "count": 0}
    up = sum(1 for v in health.values() if v)
    total = len(health)
    n = max(0, int(unhealthy_n or 0))
    detail = f"{total} services" if up == total else f"{up}/{total} services"
    if latency_ms is not None:
        try:
            detail += f" · {int(round(float(latency_ms)))} ms"
        except (TypeError, ValueError):
            pass
    return {"tone": "live" if n == 0 else "warn",
            "title": "Data feed live" if n == 0 else "Data feed degraded",
            "detail": detail, "count": n}


def _freshness_facts(now_utc) -> dict:
    """``{view: is_stale}`` for the representative scheduled views (never raises).

    ONE pipelined ``read_metas`` probe of the tiny ``:ver``/``:ts`` side keys —
    this runs on every 2s watcher tick, so it must never deserialize the payload
    envelopes (the old per-view ``read_meta`` loop re-parsed ~0.5–1 MB/tick,
    including ``options:scan`` a second time)."""
    try:
        metas = bus_client.read_metas(_HEALTH_VIEWS)
    except Exception:  # noqa: BLE001
        # A read failure is a bus problem, handled by the tick guard — don't
        # flag views stale off a transient read error.
        return {view: False for view in _HEALTH_VIEWS}
    facts: dict = {}
    for view in _HEALTH_VIEWS:
        try:
            _ver, ts = metas.get(view, (None, None))
            facts[view] = _is_view_stale(ts, now_utc, view)
        except Exception:  # noqa: BLE001
            facts[view] = False
    return facts


def _is_view_stale(ts, now_utc, view=None) -> bool:
    """Mirror of status.py:is_stale for a scheduled view (no import to avoid pulling
    the page module + requests at webgui module load). A missing ts => stale. The
    threshold is per-view (alerts.stale_after) so a slow-cadence view like the 15-min
    ``options:scan`` isn't falsely flagged between its scans."""
    # A view whose publisher only runs during the session says nothing about
    # health outside it — the scanner's newest write is legitimately ~43 h old on
    # a Sunday, which used to read as one degraded component all weekend. See
    # alerts.RTH_ONLY_VIEWS for why this is a narrow list and not a blanket gate.
    if view is not None and not alerts.expects_updates(view, now_utc):
        return False
    if not ts:
        return True
    try:
        when = _dt.datetime.fromisoformat(ts)
    except (ValueError, TypeError):
        return True
    if when.tzinfo is None:
        when = when.replace(tzinfo=_dt.timezone.utc)
    return (now_utc - when).total_seconds() > alerts.stale_after(view, now_utc)

# proxy.health() is shown as a down-banner on EVERY page build. The call is a
# blocking HTTP GET with a 3s timeout — without caching, every navigation paid it
# before first paint (and stalled up to 3s if the proxy was unreachable). Memoize
# it for a few seconds across pages; the 2s watcher tick re-warms it off-thread.
# The interval is config/services.toml [health] proxy_check_sec (audit API-05:
# every 4 s was 21,229 requests a day, 15% of all the proxy's traffic).
_HEALTH_TTL_DEFAULT = 15.0
_health_cache: dict = {"data": None, "ts": 0.0}
_services_load, _ = toml_loader(SERVICES_TOML,
                                {"health": {"proxy_check_sec": _HEALTH_TTL_DEFAULT}},
                                label="services.toml")


def health_ttl_sec() -> float:
    """Seconds between proxy health checks (5 to 300), else 15."""
    sec = _services_load().get("health")
    raw = sec.get("proxy_check_sec") if isinstance(sec, dict) else None
    if isinstance(raw, bool) or not isinstance(raw, (int, float))             or not (5 <= raw <= 300):           # a NaN fails this comparison too
        return _HEALTH_TTL_DEFAULT
    return float(raw)


def cached_health() -> dict:
    """proxy.health() memoized for ``health_ttl_sec()`` across page builds (never raises)."""
    now = _time.monotonic()
    if _health_cache["data"] is None or now - _health_cache["ts"] >= health_ttl_sec():
        _refresh_health()
    return _health_cache["data"]


def _refresh_health() -> None:
    """Probe the proxy and update the health cache (blocking — run off-thread)."""
    _health_cache["data"] = proxy.health()
    _health_cache["ts"] = _time.monotonic()



def _acknowledge(active: str, scan=None) -> None:
    """Clear the badge for the page being viewed.

    ``scan`` — the ``options:scan`` payload, when the caller (``_layout``) already
    read it this navigation, so the (large) scan payload isn't deserialized 2-3×
    per page build (the ack + the badge recompute would each re-read it)."""
    if active == "/options/scanner":                    # Scanner
        if scan is None:
            scan = bus_client.read("options:scan") or {}
        _ALERT_STATE["acked_scan"] = alerts.scanner_keys(scan)
    elif active == "/options/captured":
        # Acknowledge the current SET of captured signal ids (not the version), so
        # the badge clears on open and only re-appears on a genuinely NEW capture —
        # not on the 5-min reprice-republish, which keeps the same ids but bumps the
        # version (that version-churn was the "badge keeps showing" bug).
        _ALERT_STATE["captured_keys_ver"] = bus_client.read_version("options:captured")
        _ALERT_STATE["captured_keys"] = alerts.captured_keys(
            bus_client.read("options:captured") or {})
        _ALERT_STATE["captured_acked"] = set(_ALERT_STATE["captured_keys"])
    elif active == "/options/rescue":
        # Acknowledge the current rescue-summary version so the badge clears on
        # open and only re-appears when the manage cycle publishes a new summary.
        _ALERT_STATE["rescue_seen"] = bus_client.read_version("options:rescue_summary")
    _recompute_badges(scan)


def _recompute_badges(scan=None) -> None:
    """Refresh _NAV_BADGES from the current bus state (idempotent).

    ``scan`` may be passed in by a caller that already read ``options:scan`` this
    tick, so the (potentially large) scan payload isn't deserialized twice.
    """
    if scan is None:
        scan = bus_client.read("options:scan") or {}
    _NAV_BADGES["/options/scanner"] = alerts.unread_count(
        alerts.scanner_keys(scan), _ALERT_STATE["acked_scan"])
    # Captured: fire on a genuinely NEW captured signal (a new signal_id), NOT on
    # the periodic reprice-republish (same ids, bumped version). Deserialize the
    # payload only when the version actually moved — the cheap :ver probe gates it.
    cap_ver = bus_client.read_version("options:captured")
    if cap_ver != _ALERT_STATE["captured_keys_ver"]:
        _ALERT_STATE["captured_keys"] = alerts.captured_keys(
            bus_client.read("options:captured") or {})
        _ALERT_STATE["captured_keys_ver"] = cap_ver
    # Seed on the first PUBLISHED view after a start (a version exists), never on
    # a missing one: seeding an empty set would light the badge for every open
    # signal at the first publish.
    if _ALERT_STATE["captured_acked"] is None and cap_ver is not None:
        _ALERT_STATE["captured_acked"] = set(_ALERT_STATE["captured_keys"])
    cap_acked = _ALERT_STATE["captured_acked"]
    _NAV_BADGES["/options/captured"] = 1 if cap_acked is not None and alerts.unread_count(
        _ALERT_STATE["captured_keys"], cap_acked) else 0
    # Rescue: count of at-risk paper positions (tested + critical) from the small
    # rescue_summary view. Cleared on open (version acknowledged), so the count
    # only re-appears when the manage cycle republishes a changed summary.
    rescue, rescue_ver = bus_client.read_full("options:rescue_summary")
    rescue = rescue or {}
    n_rescue = int(rescue.get("n_tested", 0) or 0) + int(rescue.get("n_critical", 0) or 0)
    _NAV_BADGES["/options/rescue"] = n_rescue if (
        n_rescue and rescue_ver != _ALERT_STATE["rescue_seen"]) else 0


def _watcher_compute():
    """Off-thread part of a watcher tick: read the bus once, recompute badges, and
    DECIDE whether to alert. Returns an alert dict ``{"scanner": (...), "health":
    (...)}`` (each value or None), or None if nothing fires. Does NO UI work (safe
    to run via ``run.io_bound``) — the caller fires the chime/notification on the
    UI thread.

    Also surfaces STALE scheduled views + DOWN Tier-2 services (R4b/R8): the
    service health fan-out is THROTTLED to once per ``_HEALTH_PROBE_INTERVAL_SEC``
    (NOT probed every tick), and staleness/down alerts fire only on transition INTO
    bad (deduped while persistent, cleared on recovery). A "⚠"-count badge on the
    System Status nav item reflects the current unhealthy count regardless of the
    chime gate.
    """
    # Version-gated: a tick where neither view moved costs two tiny :ver probes
    # and no JSON parsing (see _WATCH_SCAN_MEMO / _WATCH_FLOW_MEMO). `scan` is read ONCE here and
    # passed to the badge helpers below.
    scan = bus_client.read_gated("options:scan", _WATCH_SCAN_MEMO)[0] or {}
    flow_view = bus_client.read_gated("options:flow_alerts", _WATCH_FLOW_MEMO)[0]
    keys = alerts.scanner_keys(scan)
    s = app_settings.load()                        # in-memory cached (no disk hit)
    now = _dt.datetime.now(tz=_CT)
    now_mono = _time.monotonic()
    now_utc = _dt.datetime.now(_dt.timezone.utc)

    # ── health / staleness facts (throttled probe) ──────────────────────────
    freshness = _freshness_facts(now_utc)
    svc_health = _probe_services_health(now_mono)
    unhealthy_n = len(alerts.unhealthy_keys(freshness, svc_health))
    _NAV_BADGES["/status"] = unhealthy_n           # badge tracks count, ungated
    # The footer card reads exactly these facts, so its count and the System
    # Status badge are one computation. Done here, off the event loop, so the 2s
    # UI tick only has labels to write.
    _STATUS_CARD.update(status_card_facts(
        svc_health, unhealthy_n, _svc_health_cache.get("latency_ms")))

    # Seed on the first tick so pre-existing signals / already-down services don't
    # alert on launch.
    if _ALERT_STATE["alerted_init"] is None:
        _ALERT_STATE["alerted"] = keys
        _ALERT_STATE["alerted_init"] = True
        _ALERT_STATE["health_alerted"] = alerts.unhealthy_keys(freshness, svc_health)
        _ALERT_STATE["health_init"] = True
        _ALERT_STATE["flow_acked"] = alerts.new_flow_alerts(flow_view, set())[1]
        # Only count the seed as done if the view was actually READABLE. On a
        # restart the first tick can hit a not-yet-ready bus and return None, which
        # seeds an EMPTY acked set — then the next tick treats the whole day's
        # backlog (up to the 50-alert cap) as new and replays it as toasts.
        _ALERT_STATE["flow_init"] = flow_view is not None
        _recompute_badges(scan)
        return None
    _recompute_badges(scan)

    # ── scanner alert ────────────────────────────────────────────────────────
    q = alerts.qualifying_new(scan, _ALERT_STATE["alerted"], s["alert_min_score"])
    scanner = None
    if alerts.should_alert(s, q, now):
        scanner = (s["alert_sound"], s["alert_volume"],
                   bool(s.get("desktop_notifications")), len(q))
    # Mark everything currently present as alerted so each signal chimes once.
    _ALERT_STATE["alerted"] |= keys

    # ── health / staleness alert (transition-deduped) ────────────────────────
    fire, next_alerted = alerts.new_health_alerts(
        freshness, svc_health, _ALERT_STATE["health_alerted"], s, now)
    _ALERT_STATE["health_alerted"] = next_alerted
    health = None
    if fire:
        health = (s["alert_sound"], s["alert_volume"],
                  bool(s.get("desktop_notifications")), len(fire))

    # ── options-flow alert (crossover + unusual activity) ────────────────────
    # ALWAYS advance the acked set (even when the toggle is off) so toggling the
    # feature back on doesn't dump the day's backlog; only FIRE when enabled.
    new_flow, _ALERT_STATE["flow_acked"] = alerts.new_flow_alerts(
        flow_view, _ALERT_STATE["flow_acked"])
    flow = None
    if not _ALERT_STATE["flow_init"]:
        # The seeding tick couldn't read the view, so flow_acked started EMPTY.
        # Adopt the current backlog SILENTLY rather than replaying the whole day.
        _ALERT_STATE["flow_init"] = flow_view is not None
    elif alerts.should_flow_alert(s, new_flow, now):
        flow = (s["alert_sound"], s["alert_volume"],
                bool(s.get("desktop_notifications")), new_flow)

    if scanner is None and health is None and flow is None:
        return None
    return {"scanner": scanner, "health": health, "flow": flow}


def _guarded_compute():
    """Run ``_watcher_compute`` but survive a Memurai/bus outage (R9).

    When the bus is down, every open page's 2s tick would otherwise raise deep in
    ``bus_client`` and NiceGUI would log a full traceback every 2 seconds. Here we
    swallow the failure, log a SINGLE "bus down" warning (memoized via
    ``_bus_outage``), and return None so the tick is a clean no-op. When the bus
    recovers, the memo resets and a one-line "bus recovered" is logged, then normal
    operation resumes.
    """
    try:
        result = _watcher_compute()
    except Exception as exc:  # noqa: BLE001 — a watcher outage must not spam logs
        # The tick died before it could measure anything, so the footer card must
        # fall back to UNKNOWN rather than keep displaying the last good reading.
        # A card still saying "Data feed live" while the backbone is down is
        # precisely the confident-looking stale value this design set out to avoid.
        _STATUS_CARD.update(status_card_facts({}, 0))
        if not _bus_outage["logged"]:
            _LOG.warning("watcher: backbone/bus unavailable (%s) — alerts paused; "
                         "logging once until it recovers.", type(exc).__name__)
            _bus_outage["logged"] = True
        return None
    if _bus_outage["logged"]:
        _LOG.info("watcher: backbone/bus recovered — alerts resumed.")
        _bus_outage["logged"] = False
    return result




def _status_card() -> None:
    """The drawer footer's live service-status card.

    Registers its three mutable parts in ``_status_refs`` so the 2s tick can
    repaint them from ``_STATUS_CARD`` without rebuilding the card. Painted at
    build time from whatever the watcher last computed, so a navigation shows the
    current state immediately rather than "unknown" for up to two seconds.

    Hidden entirely in the 68px rail (``.nav-status-card``, display-toggled in
    ``_NAV_CSS``) — the System Status icon two rows below already carries the
    same count as a corner badge when collapsed.
    """
    facts = dict(_STATUS_CARD)
    # px-[11px] + the 24px dot box put the dot on the SAME column as every rail
    # icon (border-box means the 1px outline eats into the padding). That is what
    # lets the card survive the collapse: with the text gone, the dot still lines
    # up with the icons above it instead of floating in the middle of the rail.
    with ui.row().classes(
            "nav-status-card w-full items-center gap-3 no-wrap "
            "px-[11px] py-[7px] mb-1 rounded-[9px] "
            "bg-white/[0.035] border border-white/[0.05]"):
        with ui.element("div").classes(
                "flex items-center justify-center flex-none w-6 h-6"):
            _status_refs["dot"] = ui.element("div").classes(
                f"nav-status-dot w-[7px] h-[7px] rounded-full flex-none "
                f"nav-status-{facts['tone']}")
        with ui.column().classes("nav-status-text gap-[2px] min-w-0"):
            _status_refs["title"] = ui.label(facts["title"]).classes(
                "text-[12px] font-semibold text-[#cdd7ec] whitespace-nowrap")
            _status_refs["detail"] = ui.label(facts["detail"]).classes(
                "font-mono text-[10px] text-[#6b7898] whitespace-nowrap")
        count = ui.label(str(facts["count"]) if facts["count"] else "").classes(
            "nav-status-count ml-auto font-mono text-[10px] px-[6px] py-[2px] "
            "rounded-[5px] bg-[#e5484d]/[0.16] text-[#ff8f92]")
        if facts["count"]:
            count.classes(add="nav-status-count-on")
        _status_refs["count"] = count


def _apply_status_card() -> None:
    """Write ``_STATUS_CARD`` into the mounted card (UI thread; never raises).

    The tone swap goes through ``remove=`` over the finite class set — repainting
    every 2 s, an ``add``-only recolour would stack three conflicting tone
    classes within a minute and the last one declared would win at random."""
    refs = _status_refs
    if not refs.get("dot"):
        return
    facts = _STATUS_CARD
    refs["dot"].classes(remove=_STATUS_TONE_CLASSES,
                        add=f"nav-status-{facts['tone']}")
    refs["title"].text = facts["title"]
    refs["detail"].text = facts["detail"]
    refs["count"].text = str(facts["count"]) if facts["count"] else ""
    # A class, not set_visibility — see the .nav-status-count rule in _NAV_CSS.
    if facts["count"]:
        refs["count"].classes(add="nav-status-count-on")
    else:
        refs["count"].classes(remove="nav-status-count-on")


def _toggle_pin(drawer) -> None:
    """Pin/unpin the nav rail (the header hamburger). Pinned = laid out at the
    open width with the hover rule disabled; unpinned = the icon rail. Quasar
    reacts to the width prop, so no page reload. Persisted so the drawer opens
    the way it was left."""
    pinned = not app_settings.get("nav_pinned")
    app_settings.set("nav_pinned", pinned)
    drawer.props(f"width={drawer_width(pinned)}")
    if pinned:
        drawer.classes(add="nav-pinned")
    else:
        drawer.classes(remove="nav-pinned")


def _owner_hooks() -> frame.OwnerHooks:
    """The private app's half of the frame: the counts, the registries the 2s
    watcher repaints from, the status card and the persisted pin."""
    return frame.OwnerHooks(
        badge_count=lambda path: _NAV_BADGES.get(path, 0),
        on_row_dots=_alert_refs.__setitem__,
        on_group_dots=lambda label, dots, paths:
            _group_alert_refs.__setitem__(label, (dots, paths)),
        on_tab_badge=_badge_refs.__setitem__,
        status_card=_status_card,
        pinned=lambda: bool(app_settings.get("nav_pinned")),
        on_pin=_toggle_pin,
    )


def _nav_link(path: str, label: str, icon: str, active: str) -> None:
    """One drawer row, with the owner's counts and dot registration
    (``frame._nav_link`` with this app's hooks)."""
    frame._nav_link(path, label, icon, active, _owner_hooks())


def _nav_group_link(label: str, icon: str, children, active: str) -> None:
    """One group row, with the owner's counts and dot registration."""
    frame._nav_group_link(label, icon, children, active, _owner_hooks())


@contextmanager
def _layout(active: str):
    """Render shared chrome (header, nav drawer, proxy banner).

    Yields the content container the page should populate.
    """
    _badge_refs.clear()
    _group_badge_refs.clear()
    _alert_refs.clear()
    _group_alert_refs.clear()
    # Read the (potentially large) options:scan payload ONCE per navigation and
    # share it with both the initial badge recompute here and the _acknowledge
    # below — each used to re-read it (2-3 deserializes of the day's scan per page).
    _scan = bus_client.read("options:scan") or {}
    _recompute_badges(_scan)
    ui.add_css(_NAV_CSS)
    ui.add_css(TABLE_CSS)    # app-wide fixed (sticky) table headers
    # BEFORE SUBTAB_CSS: APP_FIELD_CSS also carries generic .q-tab rules at the
    # same specificity as .compact-subtabs', so injection order decides - and
    # the subtab row's own look must win.
    ui.add_css(theme.SURFACE_CSS)    # page ground + default card frame (both entrypoints)
    ui.add_css(theme.APP_FIELD_CSS)  # boxed fields on every page, under .ns-app
    ui.add_css(SUBTAB_CSS)   # a page's own view-tab row (.compact-subtabs)
    ui.add_css(PANEL_SCROLL_CSS)  # a dashboard panel keeps its own overflow
    # config/theme.toml [typography] + [menu] — app-wide text categories and menu
    # styling, injected AFTER the baseline CSS so a configured override wins.
    # Both are "" / no-ops when the config keeps the defaults.
    if theme.FONT_HEAD_HTML:
        # config/theme.toml [typography].font_url — loads the web font (IBM Plex)
        # so [typography].family resolves. "" (no font_url) → no-op / no request.
        ui.add_head_html(theme.FONT_HEAD_HTML)
    if theme.TYPOGRAPHY_CSS:
        ui.add_css(theme.TYPOGRAPHY_CSS)
    if theme.NAV_THEME_CSS:
        ui.add_css(theme.NAV_THEME_CSS)
    # Brand identity (header lockup). The font is loaded separately from the
    # body font — it styles the wordmark only, never the data tables.
    if theme.BRAND_FONT_HEAD_HTML:
        ui.add_head_html(theme.BRAND_FONT_HEAD_HTML)
    ui.add_css(theme.BRAND_CSS)
    # Index symbols without Schwab's $ (SPX, not $SPX); futures keep /ES.
    ui.add_head_html(symbol_display.HEAD_HTML)
    # Quasar's colour variables: primary = [menu].accent (Quasar controls), and
    # dark / dark_page = the palette's card and page, so a default q-card or
    # q-menu is the app's card rather than Quasar's grey (build_quasar_colors).
    ui.colors(**theme.QUASAR_COLORS)
    # Browser tab: title = the selected menu item; favicon = this page's color.
    ui.page_title(window_title(_NAV_LABEL.get(active, theme.BRAND_NAME)))
    # The favicon is NOT injected here. It is declared by `_page`, which passes
    # it to @ui.page(favicon=…) -- see the note in `_favicon_uri`. Adding a
    # <link> here as well would restore the two-icon fight that put NiceGUI's
    # default in the tab.
    # The rail, header and group tab strip: the one frame both origins build
    # (frame.py). What only the owner has reaches it through these hooks.
    _status_refs.clear()
    frame.build(active, owner=_owner_hooks())

    # Hidden audio element used by play_alert (one per page/client).
    ui.html('<audio id="alert-audio" preload="auto"></audio>')

    # Acknowledge the badge for the page being opened, then run the app-wide
    # alert/badge watcher on every page so the chime fires regardless of route.
    # Reuse the scan payload already read above (no second deserialize).
    _acknowledge(active, scan=_scan)

    @guard_async
    async def _tick():
        # Run the blocking bus reads + the proxy health re-warm OFF the event loop;
        # then do the (UI-thread-only) chime + badge updates back here after await.
        # ``_guarded_compute`` swallows a Memurai/bus outage (logging once, not a
        # traceback every 2s) → None; ``@guard_async`` swallows a client-disconnect
        # race after the await. Either way the tick is a clean no-op.
        decision = await run.io_bound(_guarded_compute)
        # Re-warm the proxy-health memo through its TTL gate (cached_health), NOT
        # _refresh_health directly — the unconditional call made every open tab
        # issue a proxy HTTP GET every 2s, defeating the memo.
        await run.io_bound(cached_health)
        if decision:
            scanner = decision.get("scanner")
            health = decision.get("health")
            if scanner:
                sound, volume, desktop, n = scanner
                play_alert(sound, volume)
                # In-app toast in the theme's blue (Quasar's ``info``, mapped to
                # the palette's focus colour by theme.build_quasar_colors, audit
                # UI-16) with a "new"-signal icon.
                ui.notify(alerts.new_signal_text(n), icon="fiber_new", color="info")
                if desktop:
                    notify_desktop("New scanner signal",
                                   f"{n} new signal(s) meet your criteria.")
            if health:
                sound, volume, desktop, n = health
                play_alert(sound, volume)
                # Amber warning toast ([semantic] warning) — distinct from the blue scanner toast so a
                # service alert is not confused with a new trading signal.
                ui.notify(alerts.health_alert_text(n), icon="warning", color="warning")
                if desktop:
                    notify_desktop("Service alert",
                                   f"{n} component(s) stale or down — see System Status.")
            flow = decision.get("flow")
            if flow:
                sound, volume, desktop, new_flow = flow
                play_alert(sound, volume)   # one chime per tick, not per alert
                for a in new_flow:
                    bullish = (a.get("type") == "crossover" and a.get("side") == "calls_over") \
                        or (a.get("type") == "uoa" and a.get("side") == "call")
                    ui.notify(a.get("text", ""), icon="insights",
                              color="positive" if bullish else "negative")
                if desktop and new_flow:
                    notify_desktop("Options-flow alert", new_flow[0].get("text", ""))
        for route, badge in _badge_refs.items():
            _set_badge(badge, _NAV_BADGES.get(route, 0))
        # Drawer dots — same numbers, rendered as presence rather than a count.
        for route, dots in _alert_refs.items():
            _set_alert(dots, _NAV_BADGES.get(route, 0))
        for _label, (dots, paths) in _group_alert_refs.items():
            _set_alert(dots, sum(_NAV_BADGES.get(p, 0) for p in paths))
        # Footer status card — repainted from the same tick, since _watcher_compute
        # already produced its facts off the loop.
        _apply_status_card()

    ui.timer(2.0, _tick)

    # Fixed bottom market-summary marquee on every page (gated by the Settings
    # toggle). ui.footer() is fixed-position, so its DOM order doesn't matter.
    from pages import ticker
    ticker.render_ticker(active)

    # pb-10 keeps the fixed footer marquee from covering the last content row.
    with ui.column().classes("ns-app w-full p-4 gap-3 pb-10") as content:
        health = cached_health()  # memoized — no blocking HTTP on every navigation
        if not health.get("up"):
            with ui.row().classes(
                "w-full bg-red-2 text-red-10 rounded p-3 items-center gap-2"
            ):
                ui.icon("warning")
                ui.label(
                    f"schwab-proxy is not reachable at {proxy.PROXY_URL} — "
                    "start it first (python schwab-proxy/schwab_proxy.py)."
                )
        # "New trade idea" -> Open order ticket (live-order design, Phase 1). In
        # the app only: this layout is the private process's, never live_main's.
        from pages import idea_banner
        idea_banner.render()
        # "Order filled" -> the ThinkorSwim exits, priced off the fill
        # (2026-12-19). In the app only, like the idea banner.
        from pages import fill_banner
        fill_banner.render()
        yield content


# The app's LANDING page is the DESK (2026-08-18). It answers, in one screen and
# in order, the four questions a session actually opens with — what is the market
# doing, where is the structure, what should I act on, what am I holding — by
# aggregating the highest glance-value element of each page. It supersedes the
# Market Dashboard here (2026-08-16 → 2026-08-18): the macro tape is the widest
# read in the app, but it is one of those four answers, not all of them, and it
# now sits a click away under Trend & Sentiment.
#
# This is a REDIRECT rather than a second render of the Desk: rendering it at both
# paths would give one page two URLs, and the shell keys the active nav item, the
# tab strip and the breadcrumb off the route — so `/` would highlight nothing.
@app.get("/")
def _root_to_desk():
    return RedirectResponse(url="/desk")


@_page("/guide")
def guide_page() -> None:
    with _layout("/guide"):
        from pages import guide
        guide.render()


@_page("/desk")
def desk_page() -> None:
    with _layout("/desk"):
        from pages import desk
        desk.render()


@_page("/symbol")
def symbol_page(symbol: str | None = None) -> None:
    # ⚠ A @ui.page signature IS its query-parameter surface (see live_main's
    # ``_register`` and options_gamma_page below). This one is DELIBERATE — a
    # dossier must be linkable and bookmarkable — and it reaches a Redis key name
    # and a Schwab lookup, so pages.symbol.render allow-lists it through
    # shared.symbols.clean_symbol HERE, and the service allow-lists it AGAIN.
    with _layout("/symbol"):
        from pages import symbol as _symbol_page
        _symbol_page.render(symbol)


@_page("/options/scanner")
def options_scanner_page() -> None:
    with _layout("/options/scanner"):
        from pages.options import scanner
        scanner.render()


@_page("/options/paper")
def options_paper_page() -> None:
    with _layout("/options/paper"):
        from pages.options import paper
        paper.render()


@_page("/options/captured")
def options_captured_page() -> None:
    with _layout("/options/captured"):
        from pages.options import captured
        captured.render()


@_page("/options/portfolio")
def options_portfolio_page() -> None:
    with _layout("/options/portfolio"):
        from pages.options import portfolio
        portfolio.render()


@_page("/options/shares")
def options_shares_page() -> None:
    with _layout("/options/shares"):
        from pages.options import shares
        shares.render()


@_page("/options/calculator")
def options_calculator_page() -> None:
    with _layout("/options/calculator"):
        from pages.options import calculator
        calculator.render()


@_page("/options/swing")
def options_swing_page() -> None:
    with _layout("/options/swing"):
        from pages.options import swing
        swing.render()


@_page("/options/income")
def options_income_page() -> None:
    with _layout("/options/income"):
        from pages.options import income
        income.render()


@_page("/options/gamma")
def options_gamma_page(view: str | None = None, tab: str | None = None) -> None:
    # ?view=Flow PINS one view of this page (the gallery's and the public
    # screens' form: no picker, no commands); bare (view=None) is the private
    # page exactly as it has always been -- the picker, and the four commands
    # may_enqueue gates. render() coerces anything unknown back to GEX
    # (_resolve_view is total), so a stranger's string cannot 500 the page.
    #
    # ?tab=flow is the private page's own address for each subtab: it only
    # picks which subtab opens, and the page rewrites it as the reader clicks.
    # Its one destination is gamma.view_for_tab, total like _resolve_view.
    #
    # ⚠ A @ui.page function's signature IS its query-parameter surface, which is
    # how live_main's late-binding ``_s`` became settable (see _register there).
    # The rule that separates the two is "never let a parameter reach code", not
    # "never take a parameter": this one is a declared str whose only destination
    # is _resolve_view. A pin is deliberately NOT offered for ``symbol`` -- that
    # one is interpolated into a Redis key name (gamma.snapshot_view) with no
    # allow-list behind it, and nothing asks for it.
    #
    # Flow, Net Prem and Open Interest moved to Net Premium & Flow (2026-12-05):
    # an old address naming one of them follows it there with a 308, carrying
    # only the tab's own slug (never the stranger's string).
    from pages.options import gamma
    moved = gamma.view_for_tab(tab) if view is None else None
    if gamma.family_of(moved) == "flow":
        return RedirectResponse(
            f"{gamma.FAMILY_ROUTE['flow']}?tab={gamma.tab_slug(moved)}",
            status_code=308)
    with _layout("/options/gamma"):
        gamma.render(view=view, tab=tab)


@_page("/options/net-premium-flow")
def options_net_premium_flow_page(tab: str | None = None) -> None:
    # Net Premium & Flow: Dealer Positioning's options-flow views and Open
    # Interest, drawn by the same render (gamma.render(family="flow")). ``tab``
    # only picks which subtab opens (gamma.view_for_tab, total); there is no
    # ``view`` pin here, since no public screen needs one.
    with _layout("/options/net-premium-flow"):
        from pages.options import gamma
        gamma.render(family="flow", tab=tab)


@_page("/options/simulator")
def options_simulator_page() -> None:
    with _layout("/options/simulator"):
        from pages.options import simulator
        simulator.render()


@_page("/options/expected-move")
def options_expected_move_page() -> None:
    with _layout("/options/expected-move"):
        from pages.options import expected_move
        expected_move.render()


@_page("/options/rescue")
def options_rescue_page() -> None:
    with _layout("/options/rescue"):
        from pages.options import rescue
        rescue.render()


@_page("/options/matrix")
def options_matrix_page() -> None:
    with _layout("/options/matrix"):
        from pages.options import matrix
        matrix.render()


@_page("/options/flow")
def options_flow_page() -> None:
    with _layout("/options/flow"):
        from pages.options import flow
        flow.render()


@_page("/options/scalp")
def options_scalp_page() -> None:
    with _layout("/options/scalp"):
        from pages.options import scalp
        scalp.render()


@_page("/news")
def news_page() -> None:
    with _layout("/news"):
        from pages import news
        news.render()


@_page("/news/x")
def news_x_page() -> None:
    with _layout("/news/x"):
        from pages import xfeed
        xfeed.render()


@_page("/sentiment")
def sentiment_page() -> None:
    with _layout("/sentiment"):
        from pages import sentiment
        sentiment.render()


@_page("/sentiment/bullbear")
def sentiment_bullbear_page() -> None:
    with _layout("/sentiment/bullbear"):
        from pages import sentiment_bullbear
        sentiment_bullbear.render()


@_page("/sentiment/sectors")
def sentiment_sectors_page() -> None:
    with _layout("/sentiment/sectors"):
        from pages import sentiment_sectors
        sentiment_sectors.render()


@_page("/sentiment/rotation")
def sentiment_rotation_page() -> None:
    with _layout("/sentiment/rotation"):
        from pages import sentiment_rotation
        sentiment_rotation.render()


@_page("/sentiment/rrg")
def sentiment_rrg_page() -> None:
    with _layout("/sentiment/rrg"):
        from pages import sentiment_rrg
        sentiment_rrg.render()


@_page("/sentiment/momentum")
def sentiment_momentum_page(level: str = "industry") -> None:
    # ?level=stock deep-links the Stocks view (the dropdown still switches it
    # in place); render() coerces anything unknown back to industry.
    with _layout("/sentiment/momentum"):
        from pages import sentiment_momentum
        sentiment_momentum.render(level=level)


@_page("/trade")
def trade_page() -> None:
    with _layout("/trade"):
        from pages import trade_overview
        trade_overview.render()


@_page("/trade/evidence")
def trade_evidence_page() -> None:
    with _layout("/trade/evidence"):
        from pages import trade_evidence
        trade_evidence.render()


@_page("/trade/board")
def trade_board_page() -> None:
    with _layout("/trade/board"):
        from pages import trade_board
        trade_board.render()


@_page("/trade/plan")
def trade_plan_page() -> None:
    with _layout("/trade/plan"):
        from pages import trade_plan_screen
        trade_plan_screen.render()


@_page("/portfolio")
def portfolio_page() -> None:
    with _layout("/portfolio"):
        from pages import portfolio
        portfolio.render()


@_page("/eod")
def eod_page() -> None:
    with _layout("/eod"):
        from pages import eod
        eod.render()


@_page("/model-health")
def model_health_page() -> None:
    with _layout("/model-health"):
        from pages import model_health
        model_health.render()


@_page("/eod/detail")
def eod_detail_page() -> None:
    with _layout("/eod"):
        from pages import eod
        eod.render_detail()


@_page("/eod/weekly")
def eod_weekly_page() -> None:
    with _layout("/eod"):
        from pages import idea_review
        idea_review.render()


@_page("/send-order")
def send_order_page(request: Request, trade: str | None = None,
                    spec: str | None = None) -> None:
    # ⚠ A @ui.page signature IS its query-parameter surface. ``trade`` is a
    # Paper Ledger id that reaches a Redis key name and the options service, so
    # pages.send_order.render allow-lists it (shared.live_order.TRADE_ID_RE) and
    # the service allow-lists it AGAIN. ``spec`` is a token (32 hex) that only
    # LOOKS UP legs live_order_link stashed in this process; a stranger's token
    # finds nothing. ``request`` is injected, never a query
    # parameter: the authenticator code's failures count against this address.
    # Private only: never in live_screens (live-order design, Phase 1).
    with _layout("/options/paper"):
        from pages import send_order
        send_order.render(trade, _client_ip(request), spec)


@_page("/live-orders")
def live_orders_page() -> None:
    # Today's live orders and their Cancel (live-order design, Phase 3). No
    # parameters: nothing a stranger types reaches it. Private only: never in
    # live_screens.
    with _layout("/options/paper"):
        from pages import live_orders
        live_orders.render()


@_page("/social")
def social_page() -> None:
    with _layout("/social"):
        from pages import social_cards
        social_cards.render()


@app.get("/x")
def _x_to_social():
    """Post to X moved into Social Cards; an old bookmark follows it."""
    return RedirectResponse(url="/social", status_code=308)


@_page("/blog")
def blog_page() -> None:
    with _layout("/blog"):
        from pages import blog
        blog.render()


@_page("/market")
def market_page() -> None:
    with _layout("/market"):
        from pages import market
        market.render()


@_page("/status")
def status_page() -> None:
    with _layout("/status"):
        from pages import status
        status.render()


@_page("/settings")
def settings_page() -> None:
    with _layout("/settings"):
        from pages import settings
        settings.render()


@_page("/manuals")
def manuals_page() -> None:
    with _layout("/manuals"):
        from pages import manuals
        manuals.render()


@_page("/terminate")
def terminate_page() -> None:
    with _layout("/terminate"):
        from pages import terminate
        terminate.render()


if __name__ in {"__main__", "__mp_main__"}:
    # Lifecycle handlers register HERE, not at module scope: this script runs as
    # __main__ in production, so anything that later does `import main` — a
    # test, a tool, or a module doing it lazily inside a handler to dodge an
    # import cycle — re-executes this file as a second module object AFTER
    # NiceGUI has started, where app.on_startup() raises and 500s the page.
    # Inside this guard it runs once, before ui.run().
    app.on_startup(sync_captured_autoclose_setting)
    app.on_startup(sync_manual_paper_lifecycle_setting)
    # A freeze of the event loop logs where the loop is stuck (logs/webgui.log).
    import loop_watch
    app.on_startup(lambda: loop_watch.start("webgui"))

    # Bind to localhost only (single-user, localhost-first app): reachable at
    # http://localhost:8500 from this PC. This avoids listening on every network
    # interface (the default host="0.0.0.0"), which on Windows produced benign but
    # noisy `OSError [WinError 64] "network name is no longer available"` accept
    # tracebacks whenever a transient/virtual adapter (link-local 169.254.x, WSL/
    # Docker) dropped — and keeps the trading app off the LAN.
    # ``favicon`` is a real FILE on purpose, and it is the only thing that
    # answers ``/favicon.ico``. Every page already declares its own coloured SVG
    # via ``_page``, but a browser that will not take an SVG favicon — Safari
    # does not — asks for ``/favicon.ico`` regardless, and NiceGUI serves ITS
    # OWN logo there unless handed a file (``favicon.create_favicon_route``
    # only registers the route when ``is_file``). Measured on prod before this:
    # the bytes at that path were byte-identical to nicegui/static/favicon.ico.
    #
    # This is the app-wide FALLBACK, not the per-page icon: ``get_favicon_url``
    # reads ``page.favicon or app.config.favicon``, so the route colours still
    # win on every page that has one.
    ui.run(host="127.0.0.1", port=NICEGUI_PORT, title=window_title(),
           favicon=_STATIC_DIR / "img" / "favicon.ico",
           dark=True, reload=False, show=False)
