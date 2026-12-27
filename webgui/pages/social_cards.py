"""Social Cards (/social) - every blog and trade idea card, and the X composer.

One row per card, newest first: the card image, what it is and when, and three
buttons - Download (the JPEG), Post to X and Post to Meta. The last two open X's
or Business Suite's own window with the post prepared, in the wording the services
put on the row (``shared.social_posts``, the watcher's own); the reader presses the
last button there and nothing here posts. Business Suite is filled in by the Edge
add-on in ``x-poster/edge-extension``. The composer for a one-off post and Recent
posts are Post to X's (``x_post.build``), absorbed into this page.

Tier-1: the card list is two cache views (``shared.social_cards``, the module
``blog_svc`` and ``options_svc`` publish them with); image bytes reach the
browser through ``main.py``'s private ``/social/card/<key>/<fmt>`` route, which
calls ``serve`` below and reads only a file the card list names. Nothing here
draws an image, opens a database or imports a service. PRIVATE only: the route
is never registered in ``live_main``.
"""
from __future__ import annotations

import screen_names
import datetime as _dt
import json
import urllib.parse

from nicegui import run, ui

import bus_client
import repo_paths
from pages import ui_kit as kit
from pages import x_post
from pages.options import theme as _t
from pages.ui_guard import guard, guard_async
from pages.view_watch import watch_view
from shared import social_cards as cards

FORMATS = {"png": "image/png", "jpg": "image/jpeg"}
EMPTY_TEXT = "No cards yet."
SITE_OFF_TEXT = ("Trade idea cards appear here only while trade ideas are "
                 "published to the site (Settings → General).")
META_COMPOSE_URL = "https://business.facebook.com/latest/composer"
META_OPENED_TEXT = ("Business Suite is open and fills itself in. Wait for the green "
                    "note there, then press Publish. If the post stays empty with no "
                    "note, the x-poster add-on is not loaded in this browser.")
# A window of its own, as the watcher opens one. A phone opens a tab instead.
WINDOW = "popup,width=1280,height=900"

_KIND_LABEL = {"blog": "Blog", "idea": "Trade idea"}
# A finite state -> a FIXED class (never a runtime-built colour).
_KIND_CHIP = {"blog": "bg-sky-500/20 text-sky-300",
              "idea": "bg-emerald-500/20 text-emerald-300"}
_CHIP = "text-xs font-semibold rounded px-2 py-0.5"


# ── pure helpers ────────────────────────────────────────────────────────────
def rows_for(blog_payload, ideas_payload):
    """The listed cards from both views, newest first. PURE."""
    return cards.merged(blog_payload, ideas_payload)


def site_switch_off(ideas_payload):
    """True only when the ideas view SAYS trade ideas are not published to the
    site; a view not published yet says nothing. PURE."""
    return isinstance(ideas_payload, dict) and ideas_payload.get("site_enabled") is False


def filename(key, fmt):
    """``blog:alpha`` + ``png`` -> ``blog-alpha.png``. PURE."""
    return f"{str(key).replace(':', '-')}.{fmt}"


def card_url(key, fmt, download=False):
    """The route's address for one card image. PURE."""
    url = f"/social/card/{urllib.parse.quote(str(key), safe=':')}/{fmt}"
    return url + "?download=1" if download else url


def serve(key, fmt, download, blog_payload, ideas_payload, site_root):
    """What the image route answers: ``(bytes, media type, Content-Disposition
    or None)``, or ``None`` for a 404.

    The key and format are LOOKUP keys: the key must be a well-formed card key
    that a LISTED row carries, the format one of ``FORMATS``, and the file
    comes from ``read_card``, which serves only a path that row names."""
    if fmt not in FORMATS or not isinstance(key, str) or not cards.KEY_RE.fullmatch(key):
        return None
    rows = rows_for(blog_payload, ideas_payload)
    row = next((r for r in rows if r.get("key") == key), None)
    if row is None:
        return None
    data = cards.read_card(site_root, row.get(fmt), rows)
    if data is None:
        return None
    disposition = f'attachment; filename="{filename(key, fmt)}"' if download else None
    return data, FORMATS[fmt], disposition


def x_js(row):
    """Post to X's browser handler for one card: its image on the clipboard, then
    X's window with the post's text. PURE."""
    return x_post.compose_js(json.dumps(row.get("x_text") or row.get("caption") or ""),
                             json.dumps(card_url(row["key"], "jpg")), WINDOW)


def meta_js(row):
    """Post to Meta's browser handler for one card. PURE.

    Business Suite takes nothing from its address, so the post travels after the
    ``#``, which never reaches a server, and the add-on reads it (the format is
    ``composerUrl`` in ``x-poster/src/meta.js``). The add-on takes the image from the
    public site only."""
    post = {"text": row.get("meta_text") or row.get("caption") or "",
            "image": f"https://{repo_paths.SITE_HOST}/{row['jpg']}" if row.get("jpg") else None}
    url = f"{META_COMPOSE_URL}#x-poster={urllib.parse.quote(json.dumps(post), safe='')}"
    return (f"() => {{ const w = window.open({json.dumps(url)}, '_blank', {json.dumps(WINDOW)}); "
            "if (w) w.opener = null; emit({opened: !!w}); }")


def meta_toast(args):
    """``(kind, text)`` for what the browser reported back. PURE."""
    if isinstance(args, dict) and args.get("opened") is True:
        return "ok", META_OPENED_TEXT
    return "warn", x_post.BLOCKED_TEXT


def _when(at):
    """A post time as Central ``Nov 10 09:00``; a naive time is Central. PURE."""
    try:
        t = _dt.datetime.fromisoformat(str(at))
    except (TypeError, ValueError):
        return ""
    local = t.replace(tzinfo=cards.CENTRAL) if t.tzinfo is None else t.astimezone(cards.CENTRAL)
    return f"{local.strftime('%b')} {local.day} {local.strftime('%H:%M')}"


# ── page ────────────────────────────────────────────────────────────────────
def render() -> None:
    with kit.page():
        kit.header(screen_names.name("/social"))
        kit.section_title("Cards")
        box = ui.column().classes("w-full gap-2")
        kit.section_title("Post to X")
        x_post.build()

    @guard
    def _x_opened(e):
        kit.toast(*x_post.opened_toast(getattr(e, "args", None)))

    @guard
    def _meta_opened(e):
        kit.toast(*meta_toast(getattr(e, "args", None)))

    def _download(row):
        @guard
        def go(_e=None):
            ui.download(card_url(row["key"], "jpg", download=True))
        return go

    def _row(row):
        kind = row.get("kind")
        with ui.row().classes(f"{_t.CARD} w-full items-center gap-4 flex-nowrap"):
            ui.image(card_url(row["key"], "jpg")).classes("w-48 shrink-0 rounded")
            with ui.column().classes("gap-1 grow min-w-0"):
                with ui.row().classes("items-center gap-2"):
                    ui.label(_KIND_LABEL.get(kind, "Card")).classes(
                        f"{_CHIP} {_KIND_CHIP.get(kind, _t.MUTED)}")
                    ui.label(_when(row.get("at"))).classes(f"text-xs {_t.MUTED}")
                ui.label(str(row.get("title") or "")).classes(
                    f"text-sm font-semibold break-words {_t.LABEL}")
            with ui.column().classes("gap-2 shrink-0 items-stretch"):
                kit.button("Download", kind="secondary", icon="download",
                           on_click=_download(row))
                kit.button("Post to X", kind="primary", icon="open_in_new") \
                    .on("click", _x_opened, js_handler=x_js(row))
                kit.button("Post to Meta", kind="primary", icon="open_in_new") \
                    .on("click", _meta_opened, js_handler=meta_js(row))

    def _paint(blog_payload, ideas_payload):
        rows = rows_for(blog_payload, ideas_payload)
        box.clear()
        with box:
            if not rows:
                kit.empty(EMPTY_TEXT)
            if site_switch_off(ideas_payload):
                ui.label(SITE_OFF_TEXT).classes(f"w-full text-center text-sm {_t.MUTED}")
            for row in rows:
                _row(row)

    @guard_async
    async def _repaint():
        blog_payload = await run.io_bound(bus_client.read, cards.VIEW_BLOG)
        ideas_payload = await run.io_bound(bus_client.read, cards.VIEW_IDEAS)
        _paint(blog_payload, ideas_payload)

    _paint(bus_client.read(cards.VIEW_BLOG), bus_client.read(cards.VIEW_IDEAS))
    watch_view(cards.VIEW_BLOG, _repaint)
    watch_view(cards.VIEW_IDEAS, _repaint)
