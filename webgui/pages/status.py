"""System Status page — at-a-glance health of every component in the stack.

A pure-webgui page (imports only ``nicegui`` + ``bus_client``/``proxy`` + the
shared ``repo_paths``), it probes each tier of the 3-tier architecture and tells
you whether everything is up:

* **Tier 3 — Memurai** (Redis backbone, :6379) via a ``PING``.
* **Tier 1 — schwab-proxy** (:8100) via its ``/health`` (also surfaces whether a
  Schwab token is loaded).
* **Tier 2 — the five domain services** (sentiment/options/portfolio/trade/
  market, :8210–8213 and :8215) via each service's ``/health`` probe.
* **Tier 1 — webgui** itself (it's serving this page, so it's up by definition).
* **Tier 1 — webgui_live**, the PUBLIC read-only screens: a peer process on its
  own port and origin, probed over HTTP. Down, it is named here and nowhere
  else — it is absent from the health fan-out behind the rail badge and the
  chime, because the public site falling over is not a trading-stack alarm.

Below the component checks it shows a **data-freshness** table: for each domain
it reads the representative cache view's version + timestamp, so you can tell a
service is not just *up* but actively *publishing* (a service can answer
``/health`` while its scheduler is wedged). BOTH blocking halves — the component
sweep and the seven freshness probes — run off-thread via
``nicegui.run.io_bound``; the page auto-refreshes and has a manual Refresh.

Since the Phase 6 kit migration the frame is ``pages/ui_kit.py``: one header
line, two regions (the cards and the freshness table, each with its own wait),
and the palette in place of the page's own colours. ⚠ The header's stamp is
driven BY HAND — see the note in :func:`render`.

The pure builders (status wording/colors, overall rollup, age formatting,
target/freshness layout) are unit-tested in ``webgui/tests/test_status.py``; the
network/redis probes are thin and verified by screenshot.
"""
import screen_names
import datetime as _dt
import math
import subprocess
import time as _time
from urllib.parse import parse_qs, urlparse

import requests
from nicegui import run, ui

import alerts
import bus_client
import proxy
import shell as _shell
from pages import ui_kit as kit
from pages.options import theme
from pages.ui_guard import guard, guard_async
from shared.config_toml import toml_loader
import repo_paths  # live_is_system_unit, read per call (audit SE-09)
from repo_paths import (
    ENV_NAME,
    IS_DEV,  # noqa: F401 - not read here; test_status patches it by name
    MEMURAI_PORT,
    NICEGUI_LIVE_PORT,
    NICEGUI_LIVE_URL,
    NICEGUI_PORT,
    NICEGUI_URL,
    NOTIFY_TOML,
    OWNS_PROXY,
    PROXY_PORT,
    PROXY_PUBLIC_URL,
    PROXY_URL,
    REPO_ROOT,
    SERVICE_PORTS,
    SERVICE_URLS,
)

# Service-probe timeout — short so a dead service fails fast on the status sweep.
_HTTP_TIMEOUT = 2.5

# The proxy's OWN re-login page (its Step-1/2/3 form), as a BROWSER reaches it -
# which is why it is PROXY_PUBLIC_URL (the tailnet address) and not PROXY_URL,
# where 127.0.0.1 would mean the viewer's own device. Until 2026-10-11 the
# Authorize button opened this and nothing else, so a viewer who could not reach
# the tailnet could not sign in at all. The button now opens the dialog below,
# which needs only the app; this stays as the dialog's second way in.
AUTH_URL = f"{PROXY_PUBLIC_URL}/auth"

# ── the Sign in to Schwab dialog ─────────────────────────────────────────────
SIGN_IN_TITLE = "Sign in to Schwab"
SIGN_IN_BODY = ("Schwab's sign-in lasts 7 days. Renewing it takes three steps, "
                "all in this browser, and works on a phone.")
SIGN_IN_STEP_1 = "1. Log in at Schwab. It opens in a new tab."
SIGN_IN_STEP_2 = ("2. After you log in, Schwab sends that tab to a page that "
                  "will not load. That is expected. Copy the page's whole "
                  "address: on a phone, tap the address bar, then its copy "
                  "button.")
SIGN_IN_STEP_3 = ("3. Come back to this tab and press Paste and sign in. Do it "
                  "straight away: the code in the address lasts about 30 "
                  "seconds.")
SIGN_IN_PASTE_BUTTON = "Paste and sign in"
SIGN_IN_PASTE_LABEL = "Or paste the address here and press Authorize"
SIGN_IN_PASTE_EXAMPLE = "https://127.0.0.1:8182/?code=..."
SIGN_IN_PASTE_EMPTY = "Paste the address first."
SIGN_IN_CLIPBOARD_REFUSED = ("This browser would not let the app read what you "
                             "copied. Press and hold the box below, choose "
                             "Paste, and it signs in.")
# ``/status?signin=1`` opens the dialog as the page loads. It is the link the
# sign-in warning push carries (tools/token_watch.py), and the dialog writes it
# into the address bar while it is open: a phone that drops the app's
# connection while you are away logging in at Schwab reloads the page when you
# come back, and the reload lands in the dialog rather than on a bare board.
SIGN_IN_QUERY = "signin"
# A paste puts the whole address in at once; typing adds a character at a time.
# A jump of at least this many characters with a code in it signs in without
# waiting for Authorize, because the code's 30 seconds are already running.
_PASTE_JUMP_CHARS = 20
# Reads the clipboard IN THE BROWSER, inside the tap, which is what lets a phone
# allow it; the server only ever sees the text the browser hands back.
_PASTE_JS = ("() => { const c = navigator.clipboard; "
             "if (!c || !c.readText) { emit({text: null}); return; } "
             "c.readText().then((t) => emit({text: t}), "
             "() => emit({text: null})); }")
_URL_WITH_SIGN_IN_JS = (f"history.replaceState(null, '', location.pathname + "
                        f"'?{SIGN_IN_QUERY}=1')")
_URL_WITHOUT_SIGN_IN_JS = "history.replaceState(null, '', location.pathname)"
SIGN_IN_PASTE_NO_CODE = ("That address has no code in it. Copy the whole "
                         "address of the page Schwab sent you to after the "
                         "login; it contains code=.")
SIGN_IN_RETRY = ("The code lasts about 30 seconds and works once. Log in again "
                 "and paste the new address straight away.")
SIGN_IN_NO_LINK = ("The proxy did not give a Schwab login link. Check that the "
                   "proxy is up, then try again.")
SIGN_IN_DONE = "Signed in to Schwab. The sign-in lasts 7 days."
SIGN_IN_TAILNET = "Or open the proxy's own sign-in page (Tailscale only)"

# The freshness table's row rule. The palette's own hairline, not Tailwind's
# ``border-gray-700``: a warm grey rule on a navy page reads as a smudge, and a
# neutral is SURFACE wherever it lives.
_CARD_BORDER = theme.THEME["palette"]["card_border"]

# A domain's published cache is considered "stale" past this age (services that
# publish on a timer should refresh well inside this). The trade service's
# symbol figures are published once a day and only when they changed, so
# their row is allowed to be old without flagging.
_STALE_AFTER_SEC = 600

# Per-domain representative cache view + whether it is published on a schedule
# (scheduled → stale-after applies) or only on-demand (never flagged stale).
_FRESHNESS = [
    ("Sentiment", "sentiment:composite", True),
    ("Options · Scanner", "options:scan", True),
    ("Options · Gamma collector", "options:gex_status", True),
    ("Portfolio", "portfolio:positions", True),
    ("Symbol figures (daily)", "trade:symbol_tiles", False),
    ("Macro Board", "market:dashboard", True),
]


# The intraday copy's line, from the view tools/intraday_watch.py publishes.
_INTRADAY_VIEW = "system:intraday_copy"
_INTRADAY_MODES = {"measure": "measuring", "on": "on"}
# state -> the dot's Quasar colour name (the freshness table's own set).
_INTRADAY_DOT = {"ok": "positive", "warning": "warning", "problem": "negative",
                 "off": "grey"}


# ── pure builders (unit-tested) ──────────────────────────────────────────────
def intraday_line(view, now):
    """``{"state", "text", "problem"}`` for the "Intraday copy" line. ``state``
    is ok / warning / problem / off; an absent view reads as off. ``now`` is
    naive Central, like the view's own times. A reading older than the view's
    own ``fresh_for_min`` is a warning whatever it says: the watch has stopped,
    so it can no longer be trusted. PURE."""
    if not isinstance(view, dict):
        return {"state": "off", "text": "off", "problem": ""}
    word = _INTRADAY_MODES.get(view.get("mode"))
    text = ("off" if word is None
            else f"{word} · {view.get('summary') or 'nothing reported'}")
    try:
        checked = _dt.datetime.fromisoformat(view.get("checked_at"))
    except (TypeError, ValueError):
        checked = None
    when = None
    if checked is not None:
        when = checked.strftime("%H:%M" if checked.date() == now.date()
                                else "%a %H:%M")
    good_for = view.get("fresh_for_min")
    if (when is None or not isinstance(good_for, (int, float))
            or (now - checked).total_seconds() > good_for * 60):
        since = f"not checked since {when}" if when else "not checked"
        return {"state": "warning", "text": text,
                "problem": f"{since}: the check itself has stopped"}
    if word is None:
        return {"state": "off", "text": "off", "problem": ""}
    state = view.get("state")
    text = f"{text} · checked {when}"
    return {"state": state if state in ("ok", "problem") else "warning",
            "text": text, "problem": view.get("problem") or ""}


def component_targets():
    """The ordered list of components the status sweep probes.

    Each entry is ``{"key", "label", "tier", "kind", "url"}``. ``kind`` drives
    how the probe is performed: ``memurai`` (Redis ping), ``proxy`` /
    ``service`` (HTTP ``/health``), ``auth`` (Schwab OAuth token validity, read
    from the proxy ``/health``), ``tasty`` (tastytrade's stream, read from the
    proxy ``/health`` too), ``self`` (the webgui, always up), ``peer`` (a
    sibling web process on this box -- an HTTP liveness probe, no ``/health``).

    The proxy entry also carries ``owned`` and says so in its label: dev borrows
    PROD's proxy on :8100, so its card has no Restart button (see
    :func:`restart_spec`) and the label is what explains the absence.
    """
    targets = [
        {"key": "memurai", "label": "Memurai (Redis backbone)", "tier": "Tier 3",
         "kind": "memurai", "url": f"redis://127.0.0.1:{MEMURAI_PORT}"},
        {"key": "proxy", "owned": OWNS_PROXY,
         "label": ("schwab-proxy (market data / auth)" if OWNS_PROXY
                   else "schwab-proxy (shared — owned by prod)"),
         "tier": "Tier 1", "kind": "proxy", "url": PROXY_URL},
        {"key": "schwab_auth", "label": "Schwab Authorization (OAuth)",
         "tier": "Tier 1", "kind": "auth", "url": AUTH_URL},
        {"key": "tastytrade", "label": "tastytrade API (second market data feed)",
         "tier": "Tier 1", "kind": "tasty", "url": f"{PROXY_URL}/health"},
    ]
    svc_labels = {
        "sentiment": "sentiment_svc (composite + rotation)",
        "options": "options_svc (scan / gamma / paper)",
        "portfolio": "portfolio_svc (holdings + live P/L)",
        "trade": "trade_svc (symbol figures + reports)",
        "market": "market_svc (macro-ticker dashboard)",
        "news": "news_svc (public news feeds)",
        "blog": "blog_svc (site blog drafts + entries)",
        "xfeed": "xfeed_svc (X accounts feed)",
    }
    for domain, label in svc_labels.items():
        url = SERVICE_URLS.get(domain)
        if url:
            targets.append({"key": domain, "label": label, "tier": "Tier 2",
                            "kind": "service", "url": url})
    targets.append({"key": "webgui", "label": "webgui (this app)", "tier": "Tier 1",
                    "kind": "self", "url": NICEGUI_URL})
    # The PUBLIC read-only screens (webgui/live_main.py) -- a PEER of this app,
    # not a dependency of it. It is a service on this box like any other, so it
    # gets a card and a Restart button; but it is deliberately absent from
    # ``alerts.unhealthy_keys`` (main.py's 2s health fan-out, which reads
    # SERVICE_URLS), so a dead public origin never puts a warning badge on the
    # rail or chimes. Down, it is named here and nowhere else.
    targets.append({"key": "webgui_live",
                    "label": "webgui_live (public live screens)",
                    "tier": "Tier 1", "kind": "peer", "url": NICEGUI_LIVE_URL})
    return targets


def status_word(up):
    """'Online' / 'Offline' / 'Checking…' for up True / False / None."""
    return "Checking…" if up is None else ("Online" if up else "Offline")


def status_color(up):
    """Quasar color token for an up state (green / red / grey)."""
    return "grey" if up is None else ("positive" if up else "negative")


def status_icon(up):
    """Material icon name for an up state."""
    return "hourglass_empty" if up is None else (
        "check_circle" if up else "cancel")


def overall_status(results):
    """Roll component probe results up into a single banner verdict.

    ``results`` is the list of probed component dicts (each with ``up`` +
    ``label``). Returns ``{"all_up", "down", "text", "color"}``.
    """
    known = [r for r in results if r.get("up") is not None]
    down = [r["label"] for r in known if not r.get("up")]
    if not known:
        return {"all_up": False, "down": [], "color": "grey",
                "text": "Checking components…"}
    if not down:
        return {"all_up": True, "down": [], "color": "positive",
                "text": f"All systems operational — {len(known)} components online."}
    n = len(down)
    return {"all_up": False, "down": down, "color": "negative",
            "text": f"{n} component{'s' if n != 1 else ''} down: " + ", ".join(down)}


def age_text(ts, now):
    """Human 'time ago' for an ISO-8601 timestamp relative to ``now`` (aware dt).

    Returns '—' when ``ts`` is missing/unparseable. Buckets: seconds, minutes,
    hours, then days.
    """
    if not ts:
        return "—"
    try:
        when = _dt.datetime.fromisoformat(ts)
    except (ValueError, TypeError):
        return "—"
    if when.tzinfo is None:
        when = when.replace(tzinfo=_dt.timezone.utc)
    secs = (now - when).total_seconds()
    if secs < 0:
        secs = 0
    if secs < 90:
        return f"{int(secs)}s ago"
    if secs < 90 * 60:
        return f"{int(secs // 60)}m ago"
    if secs < 36 * 3600:
        return f"{int(secs // 3600)}h ago"
    return f"{int(secs // 86400)}d ago"


def is_stale(ts, now, scheduled, max_age_sec=_STALE_AFTER_SEC):
    """True if a scheduled view's timestamp is older than ``max_age_sec``.

    On-demand views (``scheduled=False``) are never stale; a missing timestamp
    on a scheduled view counts as stale (nothing has been published).
    """
    if not scheduled:
        return False
    if not ts:
        return True
    try:
        when = _dt.datetime.fromisoformat(ts)
    except (ValueError, TypeError):
        return True
    if when.tzinfo is None:
        when = when.replace(tzinfo=_dt.timezone.utc)
    return (now - when).total_seconds() > max_age_sec


def freshness_row(label, view, version, ts, now, scheduled):
    """Build one data-freshness display row.

    Returns ``{"label", "view", "version", "age", "stale", "present"}``.
    """
    present = version is not None
    return {
        "label": label,
        "view": f"cache:{view}",
        "version": version if present else "—",
        "age": age_text(ts, now) if present else "no data yet",
        # Per-view threshold (alerts.stale_after) so a slow-cadence view like the
        # 15-min options:scan isn't flagged stale between its scans — matches the
        # app-wide toast watcher (main.py) so both surfaces agree.
        # ``expects_updates`` folds into ``scheduled`` for the same reason: a view
        # whose publisher only runs during the session is not "scheduled" right
        # now, so outside the session its age is not evidence of anything. Without
        # it this table, the nav badge and the drawer's status card all reported a
        # dead scanner from Friday's close to Monday's open.
        "stale": present and is_stale(
            ts, now, scheduled and alerts.expects_updates(view, now),
            alerts.stale_after(view, now)),
        "present": present,
    }


PROXY_REAUTH_STATUS = "reauth_required"


def proxy_needs_sign_in(health):
    """True when the proxy ANSWERED and says its Schwab sign-in is dead (no
    token, expired, or rejected by Schwab). It is running: a restart cannot
    help, and Authorize can."""
    return isinstance(health, dict) and health.get("status") == PROXY_REAUTH_STATUS


def auth_status(health):
    """Map a proxy ``/health`` dict to ``(up, detail)`` for the Schwab Auth card.

    * ``up=None`` — can't tell (proxy down / no health) → grey, not counted.
    * ``up=False`` — manual re-auth needed: no token, or the **refresh** token is
      expired (the proxy can't silently recover from that).
    * ``up=True`` — authorized. An expired **access** token is still ``True`` because
      the proxy auto-refreshes it from a valid refresh token.
    """
    # ⚠ A proxy answering ``status: "reauth_required"`` is RUNNING with a dead
    # sign-in, and ``proxy.health`` reads it as ``up: False`` (anything but
    # "ok"). Until 2026-11-08 this line took that for "proxy down", returned
    # None, and the page draws Authorize only for a known up/down: the button
    # vanished exactly when the sign-in expired, which is the one time it is
    # needed. The reasons below then name which way it died.
    if not health or not (health.get("up") or proxy_needs_sign_in(health)):
        return (None, "proxy down — can't check authorization")
    if not health.get("has_token"):
        return (False, "no token — authorization required")
    # Schwab REJECTING the token outranks our stamped expiry. Observed live
    # 2026-08-22: the proxy reported refresh_token_expired False for over an
    # hour — the stamp said 7 days left — while every refresh came back
    # invalid_grant and no market data flowed. This card rendered "authorized"
    # throughout. `.get` keeps an older proxy (no such field) reading as before.
    if health.get("refresh_token_rejected"):
        return (False, "refresh token rejected by Schwab — re-authorization required")
    if health.get("refresh_token_expired"):
        return (False, "refresh token expired — re-authorization required")
    if health.get("token_expired"):
        return (True, "access token expired — proxy auto-refreshes")
    left = sign_in_left_text(health.get("refresh_token_hours_left"))
    if left is not None:
        return (True, f"authorized — sign-in lasts another {left}")
    return (True, "authorized — token valid")


def sign_in_left_text(hours):
    """'6 days 22 hours' / '23 hours' / 'under an hour', or None when ``hours``
    is not a reading (missing, text, a bool, NaN, negative). Whole hours,
    rounded DOWN: time left must never read as more than there is."""
    if isinstance(hours, bool) or not isinstance(hours, (int, float)):
        return None
    if not math.isfinite(hours) or hours < 0:
        return None
    whole = int(hours)
    if whole < 1:
        return "under an hour"
    days, rest = divmod(whole, 24)
    parts = []
    if days:
        parts.append(f"{days} day" + ("" if days == 1 else "s"))
    if rest:
        parts.append(f"{rest} hour" + ("" if rest == 1 else "s"))
    return " ".join(parts)


def sign_in_deadline(health, now):
    """When the Schwab sign-in runs out, as an aware UTC datetime, or None.

    The proxy's own stamp (``refresh_token_expires_at``) first: the clock ticks
    every second, and ``refresh_token_hours_left`` is rounded to 36 seconds, so
    a deadline rebuilt from it would jump on every sweep. The hours are the
    fallback for a proxy that does not send the stamp. A naive stamp is UTC
    (the proxy writes ``utcnow``), never Central."""
    if not health:
        return None
    stamp = health.get("refresh_token_expires_at")
    if isinstance(stamp, str) and stamp.strip():
        try:
            when = _dt.datetime.fromisoformat(stamp.strip().replace("Z", "+00:00"))
        except ValueError:
            when = None
        if when is not None:
            if when.tzinfo is None:
                when = when.replace(tzinfo=_dt.timezone.utc)
            return when.astimezone(_dt.timezone.utc)
    hours = health.get("refresh_token_hours_left")
    if isinstance(hours, bool) or not isinstance(hours, (int, float)):
        return None
    if not math.isfinite(hours) or hours < 0:
        return None
    return now + _dt.timedelta(hours=hours)


def countdown_text(seconds):
    """'6d 22:14:05', '05:59:12' or '00:00:00'. Rounded DOWN: time left must
    never read as more than there is."""
    total = max(0, int(seconds))
    days, rest = divmod(total, 86400)
    hours, rest = divmod(rest, 3600)
    minutes, secs = divmod(rest, 60)
    clock = f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{days}d {clock}" if days else clock


def countdown_level(seconds, warn_hours):
    """``ok`` (green), ``warn`` (yellow: under ``warn_hours`` left) or
    ``expired`` (red)."""
    if seconds <= 0:
        return "expired"
    if seconds < warn_hours * 3600:
        return "warn"
    return "ok"


# The clock's colour per level. Fixed classes, never built at runtime.
_CLOCK_CLASSES = {
    "ok": f"text-sm font-medium tabular-nums {theme.TXT_POS}",
    "warn": f"text-sm font-medium tabular-nums {theme.TXT_WARN}",
    "expired": f"text-sm font-medium tabular-nums {theme.TXT_NEG}",
}
CLOCK_EXPIRED_TEXT = "Auth: expired — re-authorization required"


def auth_clock_view(deadline, now, warn_hours):
    """``(text, classes)`` for the sign-in clock at ``now``."""
    left = (deadline - now).total_seconds()
    level = countdown_level(left, warn_hours)
    if level == "expired":
        return CLOCK_EXPIRED_TEXT, _CLOCK_CLASSES[level]
    return f"Auth: {countdown_text(left)} left", _CLOCK_CLASSES[level]


# When the clock turns yellow: ``[system] status_clock_warn_hours`` in
# config/notify.toml, beside the push's own ``token_warn_hours``. Read on every
# sweep (the loader is mtime-cached), so a change needs no restart.
_CLOCK_WARN_DEFAULT = 6
_notify_load, _notify_reset = toml_loader(
    NOTIFY_TOML, {"system": {"status_clock_warn_hours": _CLOCK_WARN_DEFAULT}},
    label="notify.toml")


def clock_warn_hours():
    """Hours left under which the clock is yellow; the default for a missing
    or unusable value (anything but a number from 1 to 168)."""
    try:
        raw = (_notify_load().get("system") or {}).get("status_clock_warn_hours")
    except Exception:  # noqa: BLE001 - a config read must not break the page.
        return _CLOCK_WARN_DEFAULT
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return _CLOCK_WARN_DEFAULT
    if not math.isfinite(raw) or not 1 <= raw <= 168:
        return _CLOCK_WARN_DEFAULT
    return raw


def sign_in_paste_problem(pasted):
    """Why the pasted text cannot be a sign-in, or None when it can.

    Checked here so an empty box or the wrong address is answered at once and
    in the dialog, without asking the proxy (which checks again)."""
    text = pasted.strip() if isinstance(pasted, str) else ""
    if not text:
        return SIGN_IN_PASTE_EMPTY
    try:
        codes = parse_qs(urlparse(text).query).get("code", [])
    except ValueError:
        codes = []
    if not (codes and codes[0]):
        return SIGN_IN_PASTE_NO_CODE
    return None


def sign_in_failure_text(error):
    """The proxy's own words for a refused sign-in, then what to do next."""
    return f"{error} {SIGN_IN_RETRY}"


def wants_sign_in(query):
    """Whether the page's address asks for the sign-in dialog (``?signin=1``).

    ``query`` is the request's query parameters, any mapping; anything else is
    no. Only the key's presence with a true-looking value counts, so a stray
    ``?signin=0`` does not open it."""
    try:
        value = query.get(SIGN_IN_QUERY)
    except Exception:  # noqa: BLE001 - not a mapping: not a request for it
        return False
    return isinstance(value, str) and value.strip().lower() in ("1", "true", "yes")


def clipboard_text(args):
    """The text the Paste button's browser handler sent, or None when the
    browser refused to read the clipboard (or sent nothing usable)."""
    text = args.get("text") if isinstance(args, dict) else None
    return text if isinstance(text, str) and text.strip() else None


def looks_pasted(before, after):
    """Whether the box just received a whole sign-in address in one go.

    True for a jump of :data:`_PASTE_JUMP_CHARS` or more that leaves an address
    with a code in it - a paste, which signs in at once. Typing, and editing an
    address already there, never does."""
    before = before if isinstance(before, str) else ""
    if not isinstance(after, str):
        return False
    return (len(after) - len(before) >= _PASTE_JUMP_CHARS
            and sign_in_paste_problem(after) is None)


def _page_query():
    """This page's query parameters, or ``{}`` where there is no request (the
    page harness, a test). Never raises."""
    try:
        request = ui.context.client.request
        return request.query_params if request is not None else {}
    except Exception:  # noqa: BLE001 - no request is no deep link
        return {}


# ── restart (pure spec/command builders + thin spawn) ────────────────────────
def restart_spec(target):
    """What to restart for a Status card, or ``None`` when it is not restartable.

    Returns ``{"kind": "unit", "title": ..., "name": ...}``. ``name`` is the
    systemd unit SUFFIX and is consumed verbatim by :func:`restart_command`, so
    there is no translation table between card keys and unit names -- the same
    reasoning that put the symbol universe in one config file.

    ``peer`` is the PUBLIC live-screens process (``webgui/live_main.py``). It is
    restartable in every environment, including dev: unlike the proxy and Redis
    below, nothing about it is shared -- each environment binds its own offset
    port and runs its own process, so a restart here reaches only this checkout.

    Not restartable:

    * **auth** / unknown -- the auth card's action is Authorize, not a restart.
    * **proxy when this environment does NOT own it.** Dev runs no proxy of its
      own (one rotating Schwab OAuth refresh token, so there can be only one)
      and borrows prod's, so a dev checkout's ``PROXY_PORT`` *is* prod's and
      this button would bounce the LIVE stack's market data mid-session.
    * **redis, in every environment.** It is a *system* unit -- ``systemctl
      --user`` cannot reach it without root -- and one server serves both
      environments, separated by logical DB rather than by a second install.
      Restarting it from either side takes the other's bus down. Dev already
      withheld this; prod now does too, which is the honest position rather
      than a regression.
    """
    kind = target.get("kind")
    key = target.get("key")
    if kind == "proxy":
        if not OWNS_PROXY:
            return None
        return {"kind": "unit", "title": f"Schwab Proxy :{PROXY_PORT}",
                "name": "proxy"}
    if kind == "service":
        if key not in SERVICE_PORTS:
            return None
        return {"kind": "unit", "title": f"{key}_svc :{SERVICE_PORTS[key]}",
                "name": f"{key}_svc"}
    if kind == "self":
        return {"kind": "unit", "title": f"Web GUI :{NICEGUI_PORT}",
                "name": "webgui"}
    if kind == "peer":
        return {"kind": "unit", "title": f"Live Screens :{NICEGUI_LIVE_PORT}",
                "name": "webgui_live"}
    return None


def feed_restartable(result):
    """Whether a swept card offers the FEED restart: tastytrade's, while it is
    running. It lives inside the proxy, so this is no systemd unit and
    :func:`restart_spec` stays ``None`` for it: the proxy signs in again and
    rebuilds the connections. Off or unreadable (``up`` None) there is nothing
    to restart, and a borrowed proxy's feed is not this checkout's. PURE."""
    return (result.get("kind") == "tasty" and OWNS_PROXY
            and result.get("up") is not None)


UNIT_PREFIX = f"trading-{ENV_NAME}-"


def restart_command(spec):
    """argv to restart a component's systemd **user** unit (``None`` -> ``None``).

    ``--user`` is load-bearing: it is what lets this app restart its own siblings
    with no polkit rule. The one exception is the public website once it runs
    as a system unit (audit SE-09): a sudoers file grants exactly its restart,
    start and stop, and nothing else of root.
    """
    if not spec:
        return None
    unit = f"{UNIT_PREFIX}{spec['name']}"
    if spec["name"] == "webgui_live" and repo_paths.live_is_system_unit():
        # The one exception (audit SE-09): once installed, the public website is
        # a SYSTEM unit under its own user. It is restarted through its sudoers
        # grant, which names exactly this argv and nothing else, so the words
        # must not change (sudo matches them as written).
        return ["sudo", "-n", "/usr/bin/systemctl", "restart", f"{unit}.service"]
    return ["systemctl", "--user", "restart", unit]


def _do_restart(target):
    """Spawn the restart for ``target``. Returns False if not restartable."""
    cmd = restart_command(restart_spec(target))
    if cmd is None:
        return False
    subprocess.Popen(cmd, cwd=str(REPO_ROOT))
    return True


# ── the restart confirm ──────────────────────────────────────────────────────
# Eleven of the thirteen cards carry a Restart that bounces a live
# process on this box (tastytrade's restarts a feed inside the proxy instead): the eight services, the proxy when this checkout owns it,
# the PUBLIC live screens, and this web app itself. Two of those eleven cost more
# than the component they name, so the dialog says which one you are about to
# pay. The sentences are module constants rather than literals inside render()
# so a test can pin them without copying prose.
RESTART_CONFIRM = "Restart now"
RESTART_BODY = ("It stops and starts again, and should be back online within "
                "about 15 seconds.")
RESTART_SELF_BODY = ("This web app restarts. The page you are looking at "
                     "disconnects and needs a reload in a few seconds.")
RESTART_PROXY_BUSY_BODY = (
    "The market is open. Every service reads market data through the proxy, so "
    "the whole stack loses it for about 15 seconds — after the close is safer.")

RESTART_FEED_BODY = (
    "It signs in to tastytrade again and rebuilds its connections. /ES and /NQ "
    "gamma can pause for up to five minutes; Schwab is not affected. If "
    "tastytrade refuses the sign-in, nothing changes.")
RESTART_FEED_DONE = ("Signed in to tastytrade. Its prices come back over the "
                     "next five minutes.")


def restart_body(target, market_busy=False):
    """The one sentence the Restart confirm shows for ``target``. PURE.

    ``market_busy`` is "a restart now costs live work" — see :func:`_market_busy`
    — and only the PROXY reads it: it is the one component every service depends
    on, so restarting it mid-session is a stack-wide market-data outage rather
    than one card going amber. Restarting the web app is special for the other
    reason: it takes the page that asked down with it.
    """
    kind = target.get("kind")
    if kind == "self":
        return RESTART_SELF_BODY
    if kind == "proxy" and market_busy:
        return RESTART_PROXY_BUSY_BODY
    if kind == "tasty":
        return RESTART_FEED_BODY
    return RESTART_BODY


def _market_busy():
    """Whether a restart now costs live work — regular hours OR the gamma
    collection window.

    Settings → Configuration's own predicate, IMPORTED rather than restated: a
    second copy here would be free to drift from the warning that tab already
    shows for the same reason. Imported lazily, so this page carries no
    module-level dependency on a Settings tab. It never raises — an unreadable
    calendar degrades to False, which is right: an unknown session must not put
    a market-hours warning on a dialog at midnight, and the base sentence still
    names the outage.
    """
    from pages.config_editor import market_busy
    return market_busy()


# ── network / redis probes (thin, screenshot-verified) ───────────────────────
def service_detail(body) -> str:
    """The detail line for a healthy service card, given its ``/health`` JSON.

    Surfaces ``degrades_total`` - the count of swallowed exceptions since the
    process started (``services/_degrade``). One degrade is noise; a few hundred
    in one domain is a bug that would otherwise never appear anywhere, which is
    the whole reason the counter exists. Zero is the normal case and stays a
    plain "healthy" rather than putting "- 0 degraded" on every card.

    PURE + defensive: a service predating the counter has no key, and a garbled
    value must not break the card, so anything that is not a positive int is
    treated as no reading.
    """
    n = body.get("degrades_total") if isinstance(body, dict) else None
    if isinstance(n, bool) or not isinstance(n, int) or n <= 0:
        text = "healthy"
    else:
        text = f"healthy - {n} degraded"
    for extra in (dead_letter_text(body), scheduler_age_text(body)):
        if extra:
            text = f"{text} · {extra}"
    return text


def proxy_detail(health) -> str:
    """The proxy card's detail line, from its ``/health`` dict.

    Says which mode the local market-data store is in, and how many store
    faults fell back to a plain fetch since the proxy started: those were
    visible only on ``/stats/api_calls``, which no screen reads. An older proxy
    has no ``market_store`` block and a garbled one adds nothing. PURE."""
    if proxy_needs_sign_in(health):
        return "running · Schwab sign-in required"
    if not isinstance(health, dict) or not health.get("up"):
        sc = health.get("status_code") if isinstance(health, dict) else None
        return f"HTTP {sc}" if sc else "unreachable"
    text = "healthy"
    block = health.get("market_store")
    if isinstance(block, dict) and isinstance(block.get("mode"), str):
        text = f"{text} · market data store: {block['mode']}"
        n = block.get("faults")
        if isinstance(n, int) and not isinstance(n, bool) and n > 0:
            text = f"{text} · {n} store fault{'' if n == 1 else 's'}"
    return text


def _int(value):
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _feed_state_row(label, down, reason):
    """One feed's up / down line. ``down`` None is "no reading": it is said as
    such, never as up. PURE."""
    if down is None:
        return {"label": label, "text": "no reading", "tone": "muted"}
    if down:
        text = "down" + (f" ({reason})" if isinstance(reason, str) and reason else "")
        return {"label": label, "text": text, "tone": "neg"}
    return {"label": label, "text": "up", "tone": "pos"}


def tasty_status(health):
    """The tastytrade card from the proxy's ``/health``: ``{"up", "detail"}``,
    plus ``"word"`` when it is neither up nor down. Switched off is not a fault,
    and a proxy that does not answer says nothing about tastytrade (its own card
    is the red one), so both leave ``up`` None and out of the banner."""
    h = health if isinstance(health, dict) else {}
    block = h.get("feeds")
    if not (h.get("up") or proxy_needs_sign_in(h)):
        return {"up": None, "word": "Unknown", "detail": "the proxy is not answering"}
    if not isinstance(block, dict) or block.get("mode") not in ("shadow", "on"):
        return {"up": None, "word": "Off", "detail": "switched off; Schwab serves everything"}
    if block.get("error"):
        return {"up": None, "word": "Unknown",
                "detail": "the proxy could not read its state"}

    def part(name):
        got = block.get(name)
        return got if isinstance(got, dict) else {}

    auth, feed = part("auth"), part("feed")
    if auth.get("ok") is False and auth.get("stopped") is True:
        # The proxy stops by itself only when tastytrade refuses the secret or
        # the token, so the way back is new ones, never a wait.
        why = str(auth.get("reason") or "no reason given").removeprefix("access: ")
        return {"up": False, "detail":
                f"tastytrade refused the credentials ({why}). No more automatic "
                "tries: replace them on the server, then restart the gateway"}
    if auth.get("ok") is False:
        return {"up": False, "detail": f"sign-in failing: {auth.get('reason') or 'no reason given'}"}
    if feed.get("connected") is False:
        return {"up": False, "detail": "signed in, but no streaming connection"}
    if auth.get("ok") is not True or feed.get("connected") is not True:
        return {"up": None, "word": "Unknown",
                "detail": "the proxy did not report its state"}
    tasty = part("health").get("tastytrade")
    reason = tasty.get("reason") if isinstance(tasty, dict) else None
    if reason:
        return {"up": False, "detail": str(reason)}
    rows = feed.get("sessions")
    rows = [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []
    used = sum(_int(r.get("used")) or 0 for r in rows)
    waiting = sum(_int(r.get("waiting")) or 0 for r in rows)
    live = [r for r in rows if r.get("connected")]
    wanted = [r for r in rows if r.get("connected") or _int(r.get("used"))]
    count = (f"{len(live)} of {len(wanted)}" if len(live) < len(wanted)
             else f"{len(live)}")
    bits = [f"mode {block['mode']}", "signed in",
            f"{count} connection{'s' if len(wanted) != 1 else ''}",
            f"{used:,} subscriptions"]
    if waiting:
        bits.append(f"{waiting:,} still being sent")
    return {"up": True, "detail": " · ".join(bits)}


def feeds_view(health):
    """The Status page's "Data feeds" block, from the proxy's ``/health`` dict.

    ``{"off": True, "rows": [...]}`` when the proxy has no ``feeds`` block, or
    its mode is off: one line, "Schwab only". Otherwise one row per fact: the
    mode, each feed's state and reason, which feed owns which symbols, which
    tastytrade symbols are warm (a cold one is marked), subscriptions used per
    connection, switches per symbol and the shadow comparison. Every row is
    ``{"label", "text", "tone"}`` with a tone in pos / neg / warn / muted, which
    the painter maps to the theme's state classes. The payload holds no token
    and no address, and none is added here. PURE and defensive: a garbled part
    drops its row and never raises."""
    block = health.get("feeds") if isinstance(health, dict) else None
    mode = block.get("mode") if isinstance(block, dict) else None
    if not isinstance(mode, str) or mode in ("", "off"):
        return {"off": True,
                "rows": [{"label": "Mode", "text": "Schwab only", "tone": "muted"}]}
    rows = [{"label": "Mode", "text": mode, "tone": "muted"}]
    if block.get("error"):
        rows.append({"label": "Feeds", "text": "unavailable: the proxy could not "
                     "read its feed state", "tone": "warn"})
        return {"off": False, "rows": rows}

    def part(name):
        got = block.get(name)
        return got if isinstance(got, dict) else {}

    hp = part("health")
    schwab = hp.get("schwab") if isinstance(hp.get("schwab"), dict) else {}
    tasty = hp.get("tastytrade") if isinstance(hp.get("tastytrade"), dict) else {}
    rows.append(_feed_state_row(
        "Schwab", schwab.get("down") if isinstance(schwab.get("down"), bool) else None,
        schwab.get("reason")))
    if "reason" in tasty:
        # As last checked: the proxy refreshes this reason only when it asks
        # whether tastytrade is down, not on every /health.
        reason = tasty.get("reason")
        rows.append(_feed_state_row("tastytrade", reason is not None, reason))

    router = part("router")
    owners = router.get("owners") if isinstance(router.get("owners"), dict) else {}
    for feed, name in (("schwab", "Schwab"), ("tastytrade", "tastytrade")):
        mine = sorted(str(s) for s, f in owners.items() if f == feed)
        if mine:
            rows.append({"label": f"Served by {name}", "text": ", ".join(mine),
                         "tone": "muted"})

    warm = part("warm")
    if warm:
        rows.append({"label": "tastytrade warm", "tone": "muted", "text": ", ".join(
            f"{s} ({'warm' if w else 'cold'})" for s, w in sorted(warm.items()))})

    sessions = part("feed").get("sessions")
    parts = []
    for row in sessions if isinstance(sessions, list) else []:
        if not isinstance(row, dict):
            continue
        used = _int(row.get("used"))
        if used is None:
            continue
        link = "connected" if row.get("connected") else "not connected"
        parts.append(f"connection {row.get('id')}: {used} ({link})")
    if parts:
        rows.append({"label": "Subscriptions used", "text": "; ".join(parts),
                     "tone": "muted"})

    futures = part("futures")
    for sym in sorted(futures):
        row = futures[sym]
        if not isinstance(row, dict):
            continue
        state = row.get("state")
        if state not in ("subscribed", "waiting", "not subscribed"):
            continue
        text = state
        centre = row.get("centre")
        if state == "subscribed" and isinstance(centre, (int, float)) \
                and not isinstance(centre, bool):
            text += f" · strikes centred on {centre:,.2f}"
        count = _int(row.get("contracts"))
        if count:
            text += f" · {count} contracts"
        if row.get("front"):
            text += f" · contract {row['front']}"
        rows.append({"label": f"Futures {sym}", "text": text,
                     "tone": "pos" if state == "subscribed" else "warn"
                     if state == "waiting" else "muted"})

    switches = router.get("switches") if isinstance(router.get("switches"), dict) else {}
    moved = [f"{s} {n}" for s, n in sorted(switches.items()) if _int(n)]
    if moved:
        rows.append({"label": "Switches", "text": ", ".join(moved), "tone": "warn"})

    # What to watch for flapping: requests answered by the other feed because
    # the owner's was down at the last check, and Schwab chains of a failover
    # symbol with unusable Greeks.
    fallbacks = router.get("fallbacks") if isinstance(router.get("fallbacks"), dict) else {}
    fell = [f"{s} {n}" for s, n in sorted(fallbacks.items()) if _int(n)]
    if fell:
        rows.append({"label": "Fallbacks", "text": ", ".join(fell), "tone": "warn"})
    bad = _int(schwab.get("bad_greeks_events"))
    if bad:
        rows.append({"label": "Schwab bad Greeks",
                     "text": f"{bad} chain{'' if bad == 1 else 's'}", "tone": "warn"})
    skipped = _int(block.get("health_dropped"))
    if skipped:
        rows.append({"label": "Health checks skipped", "text": str(skipped),
                     "tone": "warn"})

    shadow = part("shadow")
    for sym in sorted(shadow):
        res = shadow[sym]
        if not isinstance(res, dict):
            continue
        age = res.get("age_sec")
        when = (f" ({int(age)} s ago)"
                if isinstance(age, (int, float)) and not isinstance(age, bool) else "")
        if not res.get("warm"):
            text = "tastytrade not warm yet"
        elif res.get("error"):
            text = f"no comparison: {res['error']}"
        else:
            text = (f"{res.get('both', 0)} contracts in both, "
                    f"{res.get('only_schwab', 0)} only on Schwab, "
                    f"{res.get('only_tasty', 0)} only on tastytrade")
        rows.append({"label": f"Shadow {sym}", "text": text + when, "tone": "muted"})
    return {"off": False, "rows": rows}


def dead_letter_text(body) -> str:
    """"3 commands not run", or "" at zero. These are commands the service could
    not run: a handler failed, or a restart stranded them. They are kept for a
    person to read and are never re-run. PURE."""
    n = body.get("dead_letters") if isinstance(body, dict) else None
    if isinstance(n, bool) or not isinstance(n, int) or n <= 0:
        return ""
    return f"{n} command{'' if n == 1 else 's'} not run"


def redis_detail(up: bool, persistence: str) -> str:
    """The Redis card's detail line. Some operator and day state lives only in
    Redis (alert cooldowns, the day's X post count), so whether it is saved to
    disk at all is said here. An unknown reading adds nothing rather than
    claiming either. PURE."""
    if not up:
        return "no PING response"
    if persistence in ("snapshots", "append-only file"):
        return f"PING ok · saved to disk ({persistence})"
    if persistence == "none":
        return "PING ok · NOT saved to disk: a restart empties it"
    return "PING ok"


def scheduler_age_text(body) -> str:
    """"scheduler ran 18 s ago", or "" when the service runs no scheduler or has
    not made a pass yet. The process answering is not the service working; this
    is the number that says the loop is still going round. PURE."""
    age = body.get("scheduler_last_tick_age_s") if isinstance(body, dict) else None
    if isinstance(age, bool) or not isinstance(age, (int, float)) or age != age or age < 0:
        return ""
    if age < 90:
        return f"scheduler ran {int(age)} s ago"
    return f"scheduler ran {int(age // 60)} min ago"


def unhealthy_detail(status_code, body) -> str:
    """The detail line for a service card that is NOT up. A service that
    answered 200 and said why it is not up gets its own reason; anything else is
    the HTTP status. PURE."""
    reason = body.get("reason") if isinstance(body, dict) else None
    if status_code == 200 and isinstance(reason, str) and reason.strip():
        return reason.strip()
    return f"HTTP {status_code}"


def _probe_one(target, proxy_health=None):
    """Probe a single component target → a result dict with ``up`` + ``detail``.

    ``proxy_health`` lets the caller pass a single shared ``proxy.health()`` result
    so the ``proxy``, ``auth`` and ``tasty`` cards don't each pay the HTTP round-trip.
    """
    kind = target["kind"]
    out = dict(target)
    try:
        if kind == "self":
            out.update(up=True, detail="serving this page")
        elif kind == "memurai":
            up = bus_client.ping()
            out.update(up=up, detail=redis_detail(
                up, bus_client.persistence() if up else "unknown"))
        elif kind == "proxy":
            h = proxy_health if proxy_health is not None else proxy.health()
            # A proxy with a dead sign-in is running: the card says so, and the
            # failed sign-in shows on its auth line and turns its icon red.
            out.update(up=bool(h.get("up")) or proxy_needs_sign_in(h),
                       detail=proxy_detail(h), feeds=feeds_view(h))
        elif kind == "tasty":
            out.update(tasty_status(
                proxy_health if proxy_health is not None else proxy.health()))
        elif kind == "peer":
            # An HTTP probe, never a TCP connect: a dead accept loop stays bound
            # and passes a connect, which is how a promote once left prod
            # serving no UI at all.
            #
            # ``/favicon.ico`` because NiceGUI registers it unconditionally and
            # it renders no page -- the live app's own routes each read ten
            # cache views, which is not what a liveness probe should cost. ANY
            # HTTP answer counts as up: the question here is whether the process
            # is alive and speaking HTTP, not whether one route exists, so a
            # future NiceGUI that moved this path reports the truth rather than
            # a false Offline.
            resp = requests.get(f"{target['url']}/favicon.ico",
                                timeout=_HTTP_TIMEOUT)
            out.update(up=True,
                       detail="serving" if resp.status_code == 200
                       else f"serving (HTTP {resp.status_code})")
        elif kind == "auth":
            h = proxy_health if proxy_health is not None else proxy.health()
            up, detail = auth_status(h)
            out.update(up=up, detail=detail)
            # The clock's deadline, only for a sign-in that is good: a rejected
            # or expired one keeps its red sentence, never a count.
            deadline = (sign_in_deadline(h, _dt.datetime.now(_dt.timezone.utc))
                        if up else None)
            out["expires_at"] = deadline.isoformat() if deadline else None
        else:  # service
            resp = requests.get(f"{target['url']}/health", timeout=_HTTP_TIMEOUT)
            body = resp.json() if resp.status_code == 200 else {}
            up = resp.status_code == 200 and body.get("up") is True
            out.update(up=up,
                       detail=service_detail(body) if up
                       else unhealthy_detail(resp.status_code, body))
    except Exception as exc:  # noqa: BLE001 — a probe must never raise.
        out.update(up=False, detail=f"unreachable ({type(exc).__name__})")
    return out


def _sweep():
    """Probe every component (blocking) → list of result dicts. Runs off-thread.

    ``proxy.health()`` is fetched once and shared by the proxy + auth cards.
    """
    health = proxy.health()
    return [_probe_one(t, proxy_health=health) for t in component_targets()]


def _freshness_rows():
    """The published-data table's rows: seven ``read_meta`` probes → seven
    :func:`freshness_row` dicts. BLOCKING — runs off the event loop.

    Separated from the painting for exactly that reason. ``_sweep`` has always
    crossed ``run.io_bound`` and this half never did, so every 15 s tick, in
    every open tab, seven blocking bus reads ran on the loop.
    """
    now = _dt.datetime.now(_dt.timezone.utc)
    rows = []
    for label, view, scheduled in _FRESHNESS:
        ver, ts = bus_client.read_meta(view)
        rows.append(freshness_row(label, view, ver, ts, now, scheduled))
    return rows


# The Data feeds rows' tones, each a state class from the theme.
_FEEDS_TONE = {"pos": theme.TXT_POS, "neg": theme.TXT_NEG,
               "warn": theme.TXT_WARN, "muted": theme.MUTED}


# ── render ───────────────────────────────────────────────────────────────────
# A restart is followed by a re-sweep sooner than the 15s auto-refresh, and the
# wait on the components region is held until that sweep lands.
_RESTART_RESWEEP_SEC = 7.0
# The auto-refresh cadence, and the first tick that fills the page.
_AUTO_REFRESH_SEC = 15.0
_FIRST_SWEEP_SEC = 0.1
# The sign-in clock counts seconds (a unit convention, not a tunable).
_CLOCK_TICK_SEC = 1.0


def render():
    """The health board: one header line with a hand-driven stamp, the overall
    verdict, a card per component, then the published-data freshness table."""
    state = {"results": [], "busy": False, "hold_until": 0.0,
             "restart_target": None, "auth_clock": None,
             "warn_hours": clock_warn_hours()}

    with kit.page():
        head = kit.header(screen_names.name("/status"))
        # ⚠ THE STAMP IS DRIVEN BY HAND, and the kit is deliberately NOT edited.
        # kit.header binds its stamp to a bus view's ``:ts`` side key — the time
        # a publisher last confirmed that view current. This page has no such
        # view: its freshness is a PROBE, and nothing publishes "the stack was
        # last swept at". So the header is built with no ``view=`` (which is
        # also what keeps it from registering a poll timer that would have
        # nothing to read), the stamp is shown once here, and ``_refresh`` sets
        # it from the sweep's own clock through the same public ``set_stamp``.
        # Putting this ``set_visibility`` inside ``kit.set_stamp`` was
        # considered and rejected: a kit edit inside a page phase changes every
        # migrated page's behaviour for one page's benefit.
        head.stamp.set_visibility(True)
        head.set_stamp(None)     # "Waiting for data", never a made-up time
        with head.actions:
            refresh_btn = kit.button("Refresh", kind="secondary", icon="refresh")
        banner = ui.row().classes("w-full")
        region = kit.region("Checking components…")
        comps = region.content
        copy_box = ui.row().classes("w-full items-baseline gap-3 flex-wrap")
        kit.section_title("Data feeds")
        feeds_box = ui.column().classes("w-full gap-1")
        kit.section_title("Published data freshness")
        fresh = kit.region("Reading the published views…")

    def _paint_banner(ov):
        """The one-line verdict.

        The three raw Quasar fills (``bg-green-2`` / ``bg-red-2`` /
        ``bg-grey-3`` — the last use of that palette anywhere in the app) are
        gone. A component DOWN is the kit's one attention band, which is what a
        notice is for; all-up and still-checking are a plain line in the
        palette's own positive and muted colours, because a full-width band
        across the page for "nothing is wrong" is noise.
        """
        banner.clear()
        with banner:
            if ov["color"] == "negative":
                kit.notice(ov["text"], icon="warning")
                return
            cls = theme.TXT_POS if ov["all_up"] else theme.MUTED
            with ui.row().classes("w-full items-center gap-2"):
                ui.icon("check_circle" if ov["all_up"]
                        else "hourglass_empty").classes(cls)
                ui.label(ov["text"]).classes(f"text-sm font-medium {cls}")

    def _paint_components():
        results = state["results"]
        _paint_banner(overall_status(results))

        _paint_feeds()
        comps.clear()
        # The Schwab Authorization probe renders MERGED into the proxy card (one
        # line, Authorize + Restart side by side) — it still counts as its own
        # component in the overall banner above.
        auth = next((r for r in results if r.get("kind") == "auth"), None)
        with comps:
            for r in results:
                if r.get("kind") == "auth":
                    continue  # merged into the schwab-proxy card
                up = r.get("up")
                merged_auth = auth if r.get("kind") == "proxy" else None
                # The card icon folds a failed authorization into an otherwise-up
                # proxy so the red flag is visible at a glance.
                icon_up = up
                if merged_auth is not None and up and merged_auth.get("up") is False:
                    icon_up = False
                with ui.card().classes("w-full"):
                    # ⚠ The row WRAPS. It used to be ``no-wrap`` around a fixed
                    # 280px button slot, which cannot fit a 375px phone — and
                    # the failure is a card that scrolls sideways rather than
                    # anything that looks broken. The buttons still line up in
                    # one column, and never depended on that width: the label
                    # column grows, so the slot is flush right on every card and
                    # Restart — always last — sits in the same place on each.
                    with ui.row().classes("items-center gap-3 w-full flex-wrap"):
                        ui.icon(status_icon(icon_up)).props(
                            f"color={status_color(icon_up)}").classes("text-2xl")
                        with ui.column().classes("gap-0 grow min-w-[180px]"):
                            ui.label(r["label"]).classes(
                                f"font-medium {theme.LABEL}")
                            ui.label(f"{r['tier']} · {r['url']}").classes(
                                f"text-xs {theme.MUTED}")
                        with ui.column().classes("gap-0 items-end shrink-0"):
                            ui.badge(r.get("word") or status_word(up)).props(
                                f"color={status_color(up)}")
                            ui.label(r.get("detail", "")).classes(
                                f"text-xs {theme.MUTED}")
                            if merged_auth is not None:
                                _paint_auth_line(merged_auth)
                        with ui.row().classes("shrink-0 min-w-[120px] justify-end "
                                              "items-center gap-2 flex-wrap"):
                            if merged_auth is not None and merged_auth.get("up") is not None:
                                kit.button(
                                    "Re-authorize" if merged_auth.get("up") else "Authorize",
                                    kind="secondary", icon="login",
                                    on_click=_authorize_clicked)
                            if restart_spec(r) is not None or feed_restartable(r):
                                kit.button("Restart", kind="danger",
                                           icon="restart_alt",
                                           on_click=lambda t=r: _restart_clicked(t))

    def _paint_intraday(view):
        """One line for the copy the standby would take over from."""
        line = intraday_line(view, _dt.datetime.now())
        copy_box.clear()
        with copy_box:
            ui.icon("circle").props(
                f"color={_INTRADAY_DOT[line['state']]}").classes("text-xs")
            ui.label("Intraday copy").classes(
                f"font-medium min-w-[200px] {theme.LABEL}")
            ui.label(line["text"]).classes(f"text-sm {theme.MUTED}")
            if line["problem"]:
                ui.label(line["problem"]).classes(f"text-sm {theme.TXT_WARN}")

    def _paint_feeds():
        """The Data feeds rows, from the proxy card's own probe: no extra call."""
        proxy_row = next((r for r in state["results"]
                          if r.get("kind") == "proxy"), None)
        view = (proxy_row or {}).get("feeds")
        feeds_box.clear()
        if not view:
            return
        with feeds_box:
            for row in view["rows"]:
                with ui.row().classes("items-baseline gap-3 w-full flex-wrap"):
                    ui.label(row["label"]).classes(
                        f"font-medium min-w-[200px] {theme.LABEL}")
                    ui.label(row["text"]).classes(
                        f"text-sm {_FEEDS_TONE.get(row['tone'], theme.MUTED)}")

    def _paint_auth_line(auth):
        """The sign-in's countdown clock, or the auth sentence when there is
        no deadline to count to (rejected, expired, a proxy that does not
        say). The label is kept in ``state`` so the one-second tick can move
        it between sweeps; each sweep rebuilds the card and replaces it."""
        state["auth_clock"] = None
        deadline = None
        if auth.get("expires_at"):
            try:
                deadline = _dt.datetime.fromisoformat(auth["expires_at"])
            except (TypeError, ValueError):
                deadline = None
        if deadline is None:
            ui.label(f"Auth: {auth.get('detail', '')}").classes(
                "text-xs " + (theme.TXT_NEG if auth.get("up") is False
                              else theme.MUTED))
            return
        text, cls = auth_clock_view(
            deadline, _dt.datetime.now(_dt.timezone.utc), state["warn_hours"])
        label = ui.label(text).classes(cls)
        state["auth_clock"] = (label, deadline)

    @guard
    def _tick_auth_clock():
        held = state.get("auth_clock")
        if held is None:
            return
        label, deadline = held
        text, cls = auth_clock_view(
            deadline, _dt.datetime.now(_dt.timezone.utc), state["warn_hours"])
        if label.text != text:
            label.set_text(text)
            label.classes(replace=cls)

    def _paint_freshness(rows):
        """Draw rows ALREADY READ (see :func:`_freshness_rows`)."""
        fresh.content.clear()
        with fresh.content:
            for row in rows:
                with ui.row().classes(
                        f"items-center gap-3 w-full flex-wrap py-1 "
                        f"border-b border-[{_CARD_BORDER}] last:border-b-0"):
                    ok = row["present"] and not row["stale"]
                    color = "positive" if ok else (
                        "grey" if not row["present"] else "warning")
                    ui.icon("circle").props(f"color={color}").classes("text-xs")
                    ui.label(row["label"]).classes(
                        f"font-medium min-w-[220px] {theme.LABEL}")
                    ui.label(row["view"]).classes(
                        f"text-xs min-w-[200px] {theme.MUTED}")
                    ui.label(f"v{row['version']}").classes(
                        f"text-xs min-w-[60px] {theme.MUTED}")
                    age = row["age"] + (" · STALE" if row["stale"] else "")
                    ui.label(age).classes(
                        "text-sm " + (theme.TXT_WARN if row["stale"]
                                      else theme.MUTED))

    @guard
    def _restart_clicked(target):
        """Ask first. Every Restart on this page bounces a live process, and
        two of them cost more than the card they sit on — see
        :func:`restart_body`. The dialog is RETITLED here rather than rebuilt:
        one dialog, built at this function's own level, is what keeps it out of
        ``comps`` (cleared every 15 s, and a dialog deletes itself with its
        slot) and stops one being left behind in the page on every click."""
        state["restart_target"] = target
        restart_dlg.title.text = f"Restart {target['label']}?"
        restart_dlg.body.text = restart_body(target, market_busy=_market_busy())
        restart_dlg.open()

    def _restart_confirmed():
        """The confirmed restart. Returning anything but ``False`` closes the
        dialog, which is right for all four outcomes here: each is reported by
        a toast or a spinner, and none of them is something a second press of
        the same button would answer differently."""
        target = state["restart_target"]
        if target.get("kind") == "tasty":
            # Answered by the proxy, not spawned: the wait is on the region and
            # the call runs on its own, so the dialog can close.
            region.busy.show("Signing in to tastytrade again…")
            state["hold_until"] = (_time.monotonic()
                                   + proxy.TASTY_RESTART_TIMEOUT_SEC)
            ui.timer(0, _restart_feed, once=True)
            return
        try:
            ok = _do_restart(target)
        except Exception as exc:  # noqa: BLE001 — surface, never crash the page.
            kit.toast("error", f"Couldn't restart {target['label']}: {exc}")
            return
        if not ok:
            # ⚠ UNREACHABLE from the UI: the Restart button is only built where
            # ``restart_spec(target)`` is not None, which is exactly what
            # ``_do_restart`` re-checks. Kept deliberately — it is the one
            # branch that would otherwise report a restart that never happened.
            kit.toast("warn", f"{target['label']} can't be restarted from here.")
            return
        if target.get("kind") == "self":
            # Restarting the web app kills THIS page — no point re-sweeping it,
            # and no point spinning a wait that can never be dismissed.
            kit.toast("warn", "Restarting the web app — this page will "
                              "disconnect. Reload in a few seconds.")
            return
        # ⚠ The wait goes on the REGION, never on the Restart button:
        # ``_paint_components`` rebuilds every card every 15 s and would take
        # the button's busy timer with it, mid-wait. ``hold_until`` is what
        # stops the auto-refresh — which can land a second after the click —
        # taking the spinner down eight seconds into a fifteen-second wait.
        region.busy.show(f"Restarting {target['label']}… it should come back "
                         "online within ~15s.")
        state["hold_until"] = _time.monotonic() + _RESTART_RESWEEP_SEC
        ui.timer(_RESTART_RESWEEP_SEC, _refresh, once=True)

    @guard_async
    async def _restart_feed():
        """tastytrade's restart: say what the proxy answered, then look again."""
        try:
            ok, why = await run.io_bound(proxy.restart_tastytrade) or (
                False, "The app is stopping.")
        finally:
            state["hold_until"] = 0.0
            region.busy.hide()
        if ok:
            kit.toast("ok", RESTART_FEED_DONE)
            # the connections are opening: look once they have had time to
            ui.timer(_RESTART_RESWEEP_SEC, _refresh, once=True)
        else:
            kit.toast("error", f"Not restarted. {why}")
            await _refresh()

    # Built ONCE, at render()'s own level, and deliberately not ephemeral: the
    # same dialog serves all ten restartable cards, retitled per click. AFTER
    # ``_restart_confirmed``, so the name is bound when the kit calls it.
    restart_dlg = kit.confirm("Restart?", "", confirm_text=RESTART_CONFIRM,
                              danger=True, on_confirm=_restart_confirmed)

    # ── signing in to Schwab again ───────────────────────────────────────────
    # In the app, so it needs no tailnet and no tunnel: the browser goes to
    # Schwab for the login, and the web app hands the redirect address to the
    # proxy over loopback. The dialog is built ONCE at this level, like the
    # restart one, because ``comps`` is cleared every 15 s.
    @guard_async
    async def _authorize_clicked(_e=None):
        if _shell.is_public():
            return
        info = await run.io_bound(proxy.auth_info)
        if not info:
            kit.toast("error", SIGN_IN_NO_LINK)
            return
        state["auth_url"] = info["auth_url"]
        state["pasted"] = ""
        paste.value = ""
        sign_in_error.set_visibility(False)
        sign_in_dlg.open()
        ui.run_javascript(_URL_WITH_SIGN_IN_JS)

    @guard
    def _sign_in_toggled(e):
        if not e.value:
            ui.run_javascript(_URL_WITHOUT_SIGN_IN_JS)

    @guard
    def _open_schwab(_e=None):
        url = state.get("auth_url")
        if url:
            ui.navigate.to(url, new_tab=True)

    def _show_sign_in_problem(text):
        sign_in_error.text = text
        sign_in_error.set_visibility(True)

    @guard_async
    async def _paste_clicked(e):
        text = clipboard_text(getattr(e, "args", None))
        if text is None:
            _show_sign_in_problem(SIGN_IN_CLIPBOARD_REFUSED)
            return
        state["pasted"] = text
        paste.value = text
        await sign_in_dlg.run()

    @guard_async
    async def _paste_changed(e):
        before, state["pasted"] = state.get("pasted", ""), e.value
        if looks_pasted(before, e.value):
            await sign_in_dlg.run()

    async def _sign_in_confirmed():
        """Returning ``False`` keeps the dialog open with the reason shown."""
        if _shell.is_public():
            return None
        problem = sign_in_paste_problem(paste.value)
        if problem is None:
            kit.set_busy(sign_in_dlg.confirm)
            try:
                # Blocking for as long as Schwab takes: never on the event loop.
                answer = await run.io_bound(proxy.auth_exchange,
                                            paste.value.strip())
            finally:
                kit.set_busy(sign_in_dlg.confirm, False)
            ok, message = answer or (False, "The web app is stopping.")
            if ok:
                state["pasted"] = ""
                paste.value = ""
                kit.toast("ok", SIGN_IN_DONE)
                ui.timer(0.1, _refresh, once=True)
                return None
            problem = sign_in_failure_text(message)
        _show_sign_in_problem(problem)
        return False

    sign_in_dlg = kit.confirm(SIGN_IN_TITLE, SIGN_IN_BODY,
                              confirm_text="Authorize",
                              on_confirm=_sign_in_confirmed)
    sign_in_dlg.dialog.on_value_change(_sign_in_toggled)
    with sign_in_dlg.content:
        ui.label(SIGN_IN_STEP_1).classes(f"text-sm {theme.LABEL}")
        kit.button("Log in to Schwab", kind="secondary", icon="open_in_new",
                   on_click=_open_schwab)
        ui.label(SIGN_IN_STEP_2).classes(f"text-sm {theme.LABEL}")
        ui.label(SIGN_IN_STEP_3).classes(f"text-sm {theme.LABEL}")
        kit.button(SIGN_IN_PASTE_BUTTON, kind="primary", icon="content_paste") \
            .on("click", _paste_clicked, js_handler=_PASTE_JS)
        paste = kit.text_field(SIGN_IN_PASTE_LABEL, width="w-full",
                               placeholder=SIGN_IN_PASTE_EXAMPLE,
                               on_change=_paste_changed)
        sign_in_error = ui.label("").classes(f"text-sm {theme.TXT_NEG}")
        sign_in_error.set_visibility(False)
        ui.link(SIGN_IN_TAILNET, AUTH_URL, new_tab=True).classes(
            f"text-xs {theme.MUTED}")

    @guard_async
    async def _refresh():
        if state["busy"]:
            return
        state["busy"] = True
        kit.set_busy(refresh_btn)
        try:
            # ``or []`` / ``or ()``: run.io_bound answers None once the app is
            # stopping, and an empty board is the honest reading of that.
            state["results"] = await run.io_bound(_sweep) or []
            state["warn_hours"] = clock_warn_hours()
            _paint_components()
            _paint_intraday(await run.io_bound(bus_client.read, _INTRADAY_VIEW))
            _paint_freshness(await run.io_bound(_freshness_rows) or ())
            # LAST, and only on a sweep that completed: a stamp that advanced
            # after a failed probe would report a health check that never
            # happened. A raise leaves the previous time standing and ageing.
            head.set_stamp(_dt.datetime.now(_dt.timezone.utc).isoformat())
        finally:
            kit.set_busy(refresh_btn, False)
            fresh.busy.hide()
            if _time.monotonic() >= state["hold_until"]:
                region.busy.hide()
            state["busy"] = False

    refresh_btn.on_click(_refresh)

    # The first sweep's wait, then the sweep, then the auto-refresh. Both
    # regions spin until the first one lands; after that the board stays
    # readable and only Refresh's own button spins.
    _paint_components()          # the "Checking components…" verdict
    region.busy.show()
    fresh.busy.show()
    ui.timer(_FIRST_SWEEP_SEC, _refresh, once=True)
    ui.timer(_AUTO_REFRESH_SEC, _refresh)
    # The sign-in clock's second hand. It reads no bus and calls nothing: it
    # recomputes one label from the deadline the last sweep brought.
    ui.timer(_CLOCK_TICK_SEC, _tick_auth_clock)
    # The push's link, and a phone's reload mid-sign-in: open the dialog.
    if wants_sign_in(_page_query()):
        ui.timer(_FIRST_SWEEP_SEC, _authorize_clicked, once=True)
