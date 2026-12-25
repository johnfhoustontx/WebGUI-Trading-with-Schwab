"""The Post to X composer and the log of every X post (drawn on /social).

``Open in X`` opens X's own compose window in the reader's browser, filled in,
with the image on their clipboard: they press Post there. It needs no X keys,
reaches no service and is not logged (the page cannot see whether they posted).

``Post`` hands the post to the options service instead. It enqueues an ``x_post``
command on ``cmd:options`` and the service fits the text, attaches the image
and posts through ``shared/notify/x_post`` — which logs every attempt (market
reports, hourly trade ideas and posts from here) to ``cache:options:x_log``,
the table at the foot of the composer. Under it, ``cache:options:meta_log``:
the Facebook and Instagram posts ``shared/notify/meta_post`` makes by itself
for each trade idea and market report (this page sends nothing there).

Tier-1: the live count and preview are ``shared.x_text`` — the SAME weighted
length and fitting the service posts with, so what the page shows is what goes
out. Nothing here imports ``services.*`` or ``shared.notify``. PRIVATE only:
``bus_client.request`` refuses on the public read-only process, and the route
is never registered in ``live_main``.
"""
from __future__ import annotations

import base64
import datetime as _dt
import json
import re
from zoneinfo import ZoneInfo

from nicegui import ui

import bus_client
import symbol_display
from pages import ui_kit as kit
from pages.options import theme as _t
from pages.ui_guard import guard, guard_async
from pages.view_watch import watch_view
from shared import x_text

VIEW = "options:x_log"
META_VIEW = "options:meta_log"
DEFAULT_LINK = "https://neuralstrike.co"
DEFAULT_TAGS = "#options #trading"
IMAGE_MAX_BYTES = 5_000_000
TEXT_MAX_CHARS = 80
COMPOSE_URL = "https://x.com/intent/tweet"
OPENED_TEXT = "X is open in a new tab. Check the post there and press Post."
OPENED_IMAGE_TEXT = ("X is open in a new tab. Click in the post and press Ctrl+V "
                     "to add the image, then press Post.")
OPENED_NO_IMAGE_TEXT = ("X is open in a new tab, but the browser would not copy "
                        "the image. Allow clipboard access for this site, or "
                        "download the image and attach it there.")
BLOCKED_TEXT = "The browser blocked the X tab. Allow pop-ups for this site and try again."
_CT = ZoneInfo("America/Chicago")

_KIND = {"report": "Market report", "trade_idea": "Trade idea", "marketing": "Marketing"}
_STATUS = {"posted": "Posted", "dry_run": "Dry run", "refused": "Refused",
           "failed": "Failed", "unknown": "Unknown"}

# The counter's two states — a FIXED pair swapped with classes(remove=, add=).
COUNT_OK = _t.MUTED
COUNT_OVER = "text-rose-400"

COLUMNS = [
    {"name": "when", "label": "When", "field": "when"},
    {"name": "kind", "label": "Source", "field": "kind"},
    {"name": "status", "label": "Status", "field": "status"},
    {"name": "text", "label": "Text", "field": "text"},
    {"name": "detail", "label": "Link or reason", "field": "detail"},
]

_NETWORK = {"facebook": "Facebook", "instagram": "Instagram"}

META_COLUMNS = [
    {"name": "when", "label": "When", "field": "when"},
    {"name": "network", "label": "Network", "field": "network"},
    {"name": "kind", "label": "Source", "field": "kind"},
    {"name": "status", "label": "Status", "field": "status"},
    {"name": "reason", "label": "Reason", "field": "reason"},
    {"name": "link", "label": "Link", "field": "link"},
]



# ── pure helpers ────────────────────────────────────────────────────────────
def parse_tags(raw):
    """Hashtags typed as one string, split on spaces and commas. PURE."""
    return [t for t in re.split(r"[\s,]+", str(raw or "")) if t]


def preview(text, link, tags, max_tags=x_text.DEFAULT_MAX_TAGS):
    """``(post, weighted length)`` exactly as the service would fit it. PURE."""
    post = x_text.fit_text(text, link, x_text.hashtags([], tags, max_tags=max_tags))
    return post, x_text.weighted_len(post)


def _unfitted(text, link, tags, max_tags):
    """The post BEFORE fitting, in ``fit_text``'s own layout: body, a blank
    line, then the link and the tags on the lines under it."""
    body, link = str(text or "").strip(), str(link or "").strip()
    tail = "\n".join(p for p in (link, " ".join(
        x_text.hashtags([], tags, max_tags=max_tags))) if p)
    return "\n\n".join(p for p in (body, tail) if p)


def over_limit(text, link, tags, max_tags=x_text.DEFAULT_MAX_TAGS):
    """Whether the post as WRITTEN exceeds X's limit - i.e. the service will
    drop tags or cut the text to fit it. PURE."""
    return x_text.weighted_len(_unfitted(text, link, tags, max_tags)) > x_text.LIMIT


def _when(at):
    try:
        when = _dt.datetime.fromisoformat(str(at))
    except (TypeError, ValueError):
        return ""
    if when.tzinfo is None:
        when = when.replace(tzinfo=_dt.timezone.utc)
    local = when.astimezone(_CT)
    return f"{local.strftime('%b')} {local.day} {local.strftime('%H:%M')}"


def _short(text, limit=TEXT_MAX_CHARS):
    s = " ".join(str(text or "").split())
    return s if len(s) <= limit else s[:limit - 1].rstrip() + "…"


def log_rows(payload):
    """The log view as table rows, newest first as published. PURE.

    ``detail`` is the post's link when it went out, else why it did not."""
    posts = payload.get("posts") if isinstance(payload, dict) else None
    if not isinstance(posts, list):
        return []
    rows = []
    for p in posts:
        if not isinstance(p, dict):
            continue
        kind = p.get("kind")
        status = p.get("status")
        rows.append({
            "id": len(rows),
            "when": _when(p.get("at")),
            "kind": _KIND.get(kind, str(kind or "").replace("_", " ").capitalize()
                              or "Unknown"),
            "status": _STATUS.get(status, str(status or "unknown")
                                  .replace("_", " ").capitalize()),
            "text": _short(p.get("text")),
            "detail": str(p.get("url") or p.get("reason") or ""),
        })
    return rows


def meta_log_rows(payload):
    """The Facebook and Instagram log as table rows, newest first. PURE.

    A Facebook post that went out links the post itself; every other row links
    the trade's or report's page (Instagram's post address needs a second call
    the service does not make)."""
    posts = payload.get("posts") if isinstance(payload, dict) else None
    if not isinstance(posts, list):
        return []
    rows = []
    for p in posts:
        if not isinstance(p, dict) or p.get("network") not in _NETWORK:
            continue
        status = p.get("status")
        post_id = str(p.get("id") or "")
        link = (f"https://facebook.com/{post_id}"
                if p["network"] == "facebook" and status == "posted" and post_id
                else str(p.get("link") or ""))
        rows.append({
            "id": len(rows),
            "when": _when(p.get("at")),
            "network": _NETWORK[p["network"]],
            "kind": _KIND.get(p.get("kind"), "Unknown"),
            "status": _STATUS.get(status, str(status or "unknown")
                                  .replace("_", " ").capitalize()),
            "reason": str(p.get("reason") or ""),
            "link": link,
        })
    return rows


def command(text, tags, link, image):
    """The ``cmd:options`` command for one post. PURE. The image travels as
    base64 only when there is one - and so stays in ``cmd:options`` until the
    stream trims (~1000 commands), which is acceptable at a few posts a day."""
    args = {"text": text, "tags": list(tags), "link": link}
    if image:
        args["image_b64"] = base64.b64encode(image).decode("ascii")
    return {"type": "x_post", "args": args}


def open_js(text_id, image_id):
    """The click's browser handler for Open in X.

    It runs IN THE BROWSER, inside the click: a clipboard write or a new tab
    sent from the server afterwards has lost the click and is refused. The image
    is copied BEFORE the tab opens, because a page that lost focus may not write
    to the clipboard. It is redrawn as PNG, the one image type a clipboard takes."""
    return f"""() => {{
      const text = document.getElementById({json.dumps(text_id)}).textContent;
      const img = document.getElementById({json.dumps(image_id)});
      const open = () => {{
        const url = {json.dumps(COMPOSE_URL)} + '?text=' + encodeURIComponent(text);
        const tab = window.open(url, '_blank');
        if (tab) tab.opener = null;
        return !!tab;
      }};
      if (!img.getAttribute('src')) {{ emit({{opened: open(), image: null}}); return; }}
      const copy = async () => {{
        const png = img.decode().then(() => new Promise((ok, no) => {{
          const c = document.createElement('canvas');
          c.width = img.naturalWidth; c.height = img.naturalHeight;
          c.getContext('2d').drawImage(img, 0, 0);
          c.toBlob(b => b ? ok(b) : no(new Error('no image')), 'image/png');
        }}));
        await navigator.clipboard.write([new ClipboardItem({{'image/png': png}})]);
      }};
      copy().then(() => true, () => false)
        .then(image => emit({{opened: open(), image}}));
    }}"""


def opened_toast(args):
    """``(kind, text)`` for what the browser reported back. PURE."""
    if not isinstance(args, dict) or args.get("opened") is not True:
        return "warn", BLOCKED_TEXT
    if args.get("image") is None:
        return "ok", OPENED_TEXT
    return ("ok", OPENED_IMAGE_TEXT) if args["image"] is True else ("warn", OPENED_NO_IMAGE_TEXT)


def image_src(data):
    """A data URI for the attached image, typed by its bytes. PURE."""
    kind = "png" if data.startswith(b"\x89PNG") else "jpeg"
    return f"data:image/{kind};base64,{base64.b64encode(data).decode('ascii')}"


# ── page ────────────────────────────────────────────────────────────────────
class Composer:
    """The composer ``build`` drew: its fields and the one way to fill them.

    ``fill`` is what a Social Cards row's Post to X does - it only FILLS the
    fields and the image; nothing is sent until the composer's own confirm."""

    def __init__(self, *, card, body, link, tags, set_image, repaint):
        self.card, self.body, self.link, self.tags = card, body, link, tags
        self._set_image, self._repaint = set_image, repaint

    def fill(self, text: str, link: str, tags: str, image: bytes | None,
             name: str) -> None:
        """Replace the post, the link, the hashtags and the image. An image
        over ``IMAGE_MAX_BYTES`` is not attached (X would refuse it) and a
        toast says so, as the composer's own upload does."""
        self.body.value, self.link.value, self.tags.value = text or "", link or "", tags or ""
        if image and len(image) > IMAGE_MAX_BYTES:
            kit.toast("warn", "That image is over 5 MB - X will not take it")
            image = None
        self._set_image(image or None, name if image else None)
        self._repaint()


def build() -> Composer:
    """Draw the composer, its preview, the confirm and Recent posts into the
    current container. The caller owns the page and its header."""
    state = {"image": None, "name": None, "count_cls": COUNT_OK, "sending": False}

    kit.notice("Open in X fills in X's own post window in your browser, where you "
               "press Post; it needs no X keys. Post sends from the options service "
               "instead, with the keys in shared/notifications.json (x). While "
               "x.dry_run is on that one reaches nothing - the log below shows "
               "what would have been posted.")

    with ui.column().classes(f"{_t.CARD} w-full gap-3") as card:
        with kit.field("Post", grow=True):
            body = ui.textarea(placeholder="What do you want to say?") \
                .props(f"{kit.FIELD_PROPS} autogrow").classes("w-full")
        with ui.row().classes("w-full items-end gap-x-4 gap-y-2 flex-wrap"):
            link = kit.text_field("Link", value=DEFAULT_LINK, width="w-72")
            tags = kit.text_field("Hashtags", value=DEFAULT_TAGS, width="w-72")
            ui.space()
            count = ui.label("").classes(f"text-sm font-semibold {COUNT_OK}")
        with ui.row().classes("w-full items-center gap-3 flex-wrap"):
            upload = ui.upload(auto_upload=True, max_file_size=IMAGE_MAX_BYTES,
                               label="Image (PNG or JPEG, up to 5 MB)") \
                .props('accept="image/png,image/jpeg" flat bordered') \
                .classes("w-72")
            with ui.column().classes("gap-1") as image_box:
                thumb = ui.element("img").classes("w-48 rounded")
                image_name = ui.label("").classes(f"text-sm {_t.LABEL}")
                remove = kit.button("Remove image", kind="secondary", icon="close")
            image_box.set_visibility(False)
            ui.space()
            post_btn = kit.button("Post", kind="secondary", icon="send")
            open_btn = kit.button("Open in X", kind="primary", icon="open_in_new")
        kit.section_title("Preview")
        # Raw: Open in X posts this label's text, so a cashtag must keep its "$".
        shown = ui.label("").classes(
            f"{symbol_display.RAW_CLASS} text-sm whitespace-pre-wrap break-words {_t.LABEL}")

    kit.section_title("Recent posts")
    log_box = ui.column().classes("w-full gap-2")
    kit.section_title("Facebook and Instagram")
    meta_box = ui.column().classes("w-full gap-2")

    confirm = kit.confirm("Post to X?", "", confirm_text="Post", on_confirm=lambda: _send())

    def _values():
        return (body.value or "", link.value or "", parse_tags(tags.value))

    @guard
    def _repaint_preview(_e=None):
        text, lnk, tg = _values()
        post, n = preview(text, lnk, tg)
        count.text = f"{n} / {x_text.LIMIT}"
        cls = COUNT_OVER if over_limit(text, lnk, tg) else COUNT_OK
        if cls != state["count_cls"]:
            count.classes(remove=state["count_cls"], add=cls)
            state["count_cls"] = cls
        shown.text = post
        ready = bool(text.strip() or state["image"])
        open_btn.set_enabled(ready)
        if state["sending"]:
            return                    # the button is held until the log moves
        if ready:
            post_btn.enable()
        else:
            post_btn.disable()

    @guard_async
    async def _on_upload(e):
        f = e.file
        data = await f.read()
        if len(data) > IMAGE_MAX_BYTES:
            kit.toast("warn", "That image is over 5 MB - X will not take it")
            return
        _set_image(data, f.name)
        upload.reset()
        _repaint_preview()

    @guard
    def _on_rejected(_e=None):
        kit.toast("warn", "Only a PNG or JPEG of up to 5 MB can be attached")

    def _set_image(data, name):
        """Attach ``data`` (or, with None, clear the image) and show its name."""
        state["image"], state["name"] = data, name
        image_name.text = name or ""
        if data:
            thumb._props["src"] = image_src(data)
        else:
            thumb._props.pop("src", None)
        thumb.update()
        image_box.set_visibility(bool(data))

    @guard
    def _remove_image(_e=None):
        _set_image(None, None)
        _repaint_preview()

    @guard
    def _opened(e):
        kit.toast(*opened_toast(getattr(e, "args", None)))

    def _send():
        text, lnk, tg = _values()
        try:
            bus_client.request("options", command(text, tg, lnk, state["image"]))
        except Exception:         # noqa: BLE001 - reported on screen, not raised
            kit.toast("error", "Could not reach the options service")
            return
        # Held until the log moves (the service's answer) or the kit's backstop.
        state["sending"] = True
        kit.set_busy(post_btn)
        kit.toast("info", "Sent to the options service - the log below shows the result")

    def _release():
        state["sending"] = False
        kit.set_busy(post_btn, False)
        _repaint_preview()

    # The kit's backstop re-enables the button on its own; route it through
    # _release so an empty composer is disabled again rather than left live.
    post_btn._kit_gate = lambda: _release() if state["sending"] else _repaint_preview()

    @guard
    def _ask(_e=None):
        text, lnk, tg = _values()
        post, _n = preview(text, lnk, tg)
        confirm.body.text = post + ("\n\n[with image]" if state["image"] else "")
        confirm.body.classes(add="whitespace-pre-wrap")
        confirm.open()

    @guard
    def _repaint_log():
        if state["sending"]:
            _release()
        rows = log_rows(bus_client.read(VIEW))
        log_box.clear()
        with log_box:
            if rows:
                kit.table(COLUMNS, rows, row_key="id")
            else:
                kit.empty("Nothing posted yet.")

    @guard
    def _repaint_meta():
        rows = meta_log_rows(bus_client.read(META_VIEW))
        meta_box.clear()
        with meta_box:
            if rows:
                kit.table(META_COLUMNS, rows, row_key="id")
            else:
                kit.empty("Nothing posted to Facebook or Instagram yet. Each trade "
                          "idea and market report posts there by itself once the "
                          "meta block of the notifications file is set up.")

    for field in (body, link, tags):
        field.on_value_change(_repaint_preview)
    upload.on_upload(_on_upload)
    upload.on_rejected(_on_rejected)
    remove.on_click(_remove_image)
    post_btn.on_click(_ask)
    open_btn.on("click", _opened, js_handler=open_js(shown.html_id, thumb.html_id))

    _repaint_preview()
    _repaint_log()
    _repaint_meta()
    watch_view(VIEW, _repaint_log)
    watch_view(META_VIEW, _repaint_meta)
    return Composer(card=card, body=body, link=link, tags=tags,
                    set_image=_set_image, repaint=_repaint_preview)
