"""Social Cards (/social) - every report, trade idea and blog card, ready to post.

Three tabs. **Cards** has one card open on top, with its post as X and as Facebook
and Instagram will show it, over a grid of all of them, newest first. **Write a
post** and **Post history** are ``x_post.build``.

Each card has three buttons - Download (the JPEG), Post to X and Post to Meta. The
last two open X's or Business Suite's own window with the post prepared, in the
wording the services put on the row (``shared.social_posts``, the watcher's own);
the reader presses the last button there and nothing here posts. Business Suite is
filled in by the Edge add-on in ``x-poster/edge-extension``. "Opened in X" means the
window was opened from this page (``app_settings``), never that the post went out:
the app cannot see that.

Tier-1: the card list is three cache views (``shared.social_cards.VIEWS``, published
by ``blog_svc`` and ``options_svc``); image bytes reach the browser through
``main.py``'s private ``/social/card/<key>/<fmt>`` route, which calls ``serve`` below
and reads only a file the card list names. Nothing here draws an image, opens a
database or imports a service. PRIVATE only: the route is never registered in
``live_main``.
"""
from __future__ import annotations

import screen_names
import datetime as _dt
import json
import urllib.parse

from nicegui import run, ui

import app_settings
import bus_client
import repo_paths
import symbol_display
from pages import ui_kit as kit
from pages import x_post
from pages.options import theme as _t
from pages.ui_guard import guard, guard_async
from pages.view_watch import watch_view
from shared import social_cards as cards
from shared import x_text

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

_KIND_LABEL = {"report": "Market report", "idea": "Trade idea", "blog": "Blog"}
# A finite state -> a FIXED class (never a runtime-built colour).
_KIND_TEXT = {"report": "text-violet-300", "idea": "text-emerald-300", "blog": "text-sky-300"}
_RING, _RING_ON = "ring-1 ring-transparent", "ring-1 ring-indigo-400"
FILTERS = {"all": "All", "report": "Market reports", "idea": "Trade ideas", "blog": "Blog",
           "todo": "Still to open"}
NETWORKS = {"x": "X", "m": "Facebook and Instagram"}
PAGE_SIZE = 12
KEEP_OPENED = 300
OPENED_KEY = "social_opened"
NONE_LEFT_TEXT = "Every card here has been opened."


# ── pure helpers ────────────────────────────────────────────────────────────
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


def serve(key, fmt, download, payloads, site_root):
    """What the image route answers: ``(bytes, media type, Content-Disposition
    or None)``, or ``None`` for a 404.

    The key and format are LOOKUP keys: the key must be a well-formed card key
    that a LISTED row carries, the format one of ``FORMATS``, and the file
    comes from ``read_card``, which serves only a path that row names."""
    if fmt not in FORMATS or not isinstance(key, str) or not cards.KEY_RE.fullmatch(key):
        return None
    rows = cards.merged(*payloads)
    row = next((r for r in rows if r.get("key") == key), None)
    if row is None:
        return None
    data = cards.read_card(site_root, row.get(fmt), rows)
    if data is None:
        return None
    disposition = f'attachment; filename="{filename(key, fmt)}"' if download else None
    return data, FORMATS[fmt], disposition


def shown_in(row, which, opened):
    """Whether ``row`` belongs under the filter ``which``. PURE."""
    if which == "todo":
        return not {"x", "m"} <= set(opened.get(row["key"], ""))
    return which == "all" or row.get("kind") == which


def status(done):
    """``(text, every window opened)`` for a card's opened letters. PURE."""
    x, m = "x" in done, "m" in done
    text = ("Opened in X and Meta" if x and m else "Opened in X, not in Meta" if x
            else "Opened in Meta, not in X" if m else "Not opened yet")
    return text, x and m


def with_opened(opened, key, letter):
    """``opened`` with one more window noted, the newest ``KEEP_OPENED`` kept. PURE."""
    out = dict(opened) if isinstance(opened, dict) else {}
    done = str(out.pop(key, ""))
    out[key] = done if letter in done else done + letter
    return dict(list(out.items())[-KEEP_OPENED:])


def post_text(row, network):
    """The post as that network's button opens it. PURE."""
    return row.get("x_text" if network == "x" else "meta_text") or row.get("caption") or ""


def x_js(row):
    """Post to X's browser handler for one card: its image on the clipboard, then
    X's window with the post's text. PURE."""
    return x_post.compose_js(json.dumps(post_text(row, "x")),
                             json.dumps(card_url(row["key"], "jpg")), WINDOW)


def meta_js(row):
    """Post to Meta's browser handler for one card. PURE.

    Business Suite takes nothing from its address, so the post travels after the
    ``#``, which never reaches a server, and the add-on reads it (the format is
    ``composerUrl`` in ``x-poster/src/meta.js``). The add-on takes the image from the
    public site only."""
    post = {"text": post_text(row, "m"),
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
    state = {"payloads": [bus_client.read(v) for v in cards.VIEWS], "sel": None, "net": "x",
             "filter": "all", "shown": PAGE_SIZE}

    with kit.page():
        kit.header(screen_names.name("/social"))
        with ui.tabs().classes("compact-tabs").props("dense no-caps align=left") as tabs:
            tab_cards, tab_write, tab_history = ui.tab("Cards"), ui.tab("Write a post"), ui.tab("Post history")
        with ui.tab_panels(tabs, value=tab_cards, animated=False).classes("w-full bg-transparent"):
            with ui.tab_panel(tab_cards).classes("p-0 gap-5"):
                top = ui.column().classes("w-full")
                with ui.tabs(value="all").classes("compact-subtabs max-w-full") \
                        .props("dense no-caps align=left outside-arrows mobile-arrows") as filters:
                    for key, label in FILTERS.items():
                        ui.tab(key, label=label)
                note = ui.column().classes("w-full")
                grid = ui.element("div").classes("w-full grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-5")
                foot = ui.row().classes("w-full justify-center")
            write = ui.tab_panel(tab_write).classes("p-0 gap-4")
            history = ui.tab_panel(tab_history).classes("p-0 gap-4")
        with write:
            x_post.build(history)

    def _opened():
        got = app_settings.get(OPENED_KEY)
        return got if isinstance(got, dict) else {}

    def _note(row, letter, toast):
        @guard
        def go(e):
            args = getattr(e, "args", None)
            kit.toast(*toast(args))
            if isinstance(args, dict) and args.get("opened") is True:
                app_settings.set(OPENED_KEY, with_opened(_opened(), row["key"], letter))
                _paint()
        return go

    def _download(row):
        @guard
        def go(_e=None):
            ui.download(card_url(row["key"], "jpg", download=True))
        return go

    def _buttons(row, main=False):
        kind = "primary" if main else "secondary"
        with ui.row().classes("w-full gap-2 mt-auto flex-wrap"):
            kit.button("Download", kind="secondary", icon="download",
                       on_click=_download(row)).classes("grow")
            kit.button("Post to X", kind=kind, icon="open_in_new" if main else None) \
                .classes("grow").on("click", _note(row, "x", x_post.opened_toast), js_handler=x_js(row))
            kit.button("Post to Meta", kind=kind, icon="open_in_new" if main else None) \
                .classes("grow").on("click", _note(row, "m", meta_toast), js_handler=meta_js(row))

    def _what(row):
        with ui.row().classes(f"items-center gap-2 text-sm {_t.MUTED}"):
            ui.label(_KIND_LABEL.get(row.get("kind"), "Card")).classes(
                f"font-semibold {_KIND_TEXT.get(row.get('kind'), _t.LABEL)}")
            ui.label(_when(row.get("at")))

    def _status(row, opened):
        text, done = status(str(opened.get(row["key"], "")))
        ui.label(text).classes(f"text-sm {_t.MUTED if done else _t.TXT_WARN}")

    @guard
    def _pick_net(e):
        state["net"] = e.value
        _paint_top()

    def _pick(row):
        @guard
        def go(_e=None):
            state["sel"] = row["key"]
            _paint()
            ui.run_javascript("window.scrollTo({top: 0, behavior: 'smooth'})")
        return go

    @guard
    def _pick_filter(e):
        state["filter"], state["shown"] = e.value, PAGE_SIZE
        _paint_grid()

    @guard
    def _older(_e=None):
        state["shown"] += PAGE_SIZE
        _paint_grid()

    def _rows():
        return cards.merged(*state["payloads"])

    def _selected(rows):
        return next((r for r in rows if r["key"] == state["sel"]), rows[0] if rows else None)

    def _paint_top():
        row = _selected(_rows())
        top.clear()
        if row is None:
            return
        text = post_text(row, state["net"])
        with top, ui.element("div").classes(f"{_t.CARD} w-full grid grid-cols-1 lg:grid-cols-2 gap-6"):
            ui.element("img").props(f'src="{card_url(row["key"], "jpg")}"') \
                .classes("w-full rounded self-start")
            with ui.column().classes("w-full min-w-0 gap-3"):
                with ui.row().classes("items-center gap-3"):
                    _what(row)
                    _status(row, _opened())
                kit.section_title(str(row.get("title") or ""), level=1).classes("break-words")
                with ui.row().classes("w-full items-center justify-between"):
                    with ui.tabs(value=state["net"], on_change=_pick_net).classes("compact-subtabs") \
                            .props("dense no-caps align=left"):
                        for key, label in NETWORKS.items():
                            ui.tab(key, label=label)
                    if state["net"] == "x":
                        ui.label(f"{x_text.weighted_len(text)} of {x_text.LIMIT} characters") \
                            .classes(f"text-sm {_t.MUTED}")
                # Raw: this is the post, so a cashtag keeps its "$".
                ui.label(text).classes(f"{symbol_display.RAW_CLASS} w-full text-sm whitespace-pre-wrap "
                                       f"break-words {_t.LABEL}")
                _buttons(row, main=True)

    def _tile(row, on, opened):
        with ui.column().classes(f"{_t.CARD} w-full gap-3 {_RING_ON if on else _RING}"):
            title = str(row.get("title") or "")
            ui.element("img").props(f'src="{card_url(row["key"], "jpg")}" loading="lazy" role="button" '
                                    'tabindex="0" alt="Show this card above"') \
                .classes("w-full rounded cursor-pointer") \
                .on("click", _pick(row)).on("keydown.enter", _pick(row))
            with ui.column().classes("gap-1"):
                _what(row)
                kit.section_title(title).classes("break-words")
                _status(row, opened)
            _buttons(row)

    def _paint_grid():
        rows, opened = _rows(), _opened()
        found = [r for r in rows if shown_in(r, state["filter"], opened)]
        sel = _selected(rows)
        note.clear()
        grid.clear()
        foot.clear()
        off = site_switch_off(state["payloads"][cards.VIEWS.index(cards.VIEW_IDEAS)])
        note.set_visibility(off or not found)
        with note:
            if not found:
                kit.empty(NONE_LEFT_TEXT if rows and state["filter"] == "todo" else EMPTY_TEXT)
            if off:
                ui.label(SITE_OFF_TEXT).classes(f"w-full text-center text-sm {_t.MUTED}")
        with grid:
            for row in found[:state["shown"]]:
                _tile(row, row is sel, opened)
        if len(found) > state["shown"]:
            with foot:
                kit.button("Show older cards", kind="secondary", on_click=_older)

    def _paint():
        _paint_top()
        _paint_grid()

    @guard_async
    async def _repaint():
        state["payloads"] = [await run.io_bound(bus_client.read, v) for v in cards.VIEWS]
        _paint()

    filters.on_value_change(_pick_filter)
    _paint()
    for view in cards.VIEWS:
        watch_view(view, _repaint)
