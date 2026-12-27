"""The generated picture for a blog entry (``services/pictures``).

It is started when a file is uploaded, so it is usually ready by the time the
draft has been read and published. An entry published sooner is on the site at
once, but joins the Blog list (``blog.json``, which the site and the x-poster
watcher read) only when its picture is settled, or after ``[pictures] hold_min``
minutes: the watcher takes an entry's image once.

``data/pictures/<document digest>.png`` is a picture; ``<digest>.none`` says one
was tried and did not pass, and the plain card (``card.py``) is used. Named by the
document, so a replacement gets a picture of its own. An entry from before this
existed has neither, and keeps its plain card.

This is the one place the blog service asks Claude or the price proxy for
anything, and only through ``studio.make``.
"""
import datetime as dt
import hashlib
import logging
import os
import re

import repo_paths
from services import _degrade
from services.blog_svc import _trace, card as card_mod
from services.pictures import studio, worker

log = logging.getLogger("blog_svc.pictures")

AREA = "blog.pictures"
_DIGEST = re.compile(r"^[0-9a-f]{64}$")


def _folder():
    return repo_paths.BLOG_DATA / "pictures"


def _path(row, end):
    digest = row.get("digest") if isinstance(row, dict) else None
    return _folder() / f"{digest}.{end}" if isinstance(digest, str) and _DIGEST.match(digest) else None


def picture(row):
    """The PNG bytes of the entry's picture, or None."""
    path = _path(row, "png")
    try:
        return path.read_bytes() if path is not None and path.is_file() else None
    except OSError:
        return None


def settled(row):
    return any(p is not None and p.is_file() for p in (_path(row, "png"), _path(row, "none")))


def card_digest(row):
    """What the entry's card is drawn from: its picture when it has one, else the
    plain card's own words."""
    data = picture(row)
    return "picture-" + hashlib.sha256(data).hexdigest() if data else card_mod.digest(row)


def render(row):
    """The card's PNG bytes: the picture, or the plain card."""
    return picture(row) or card_mod.render_blog_card(row)


def _age_min(iso):
    try:
        then = dt.datetime.fromisoformat(str(iso))
        then = then if then.tzinfo else then.replace(tzinfo=dt.timezone.utc)
        return (dt.datetime.now(dt.timezone.utc) - then).total_seconds() / 60
    except (TypeError, ValueError):
        return float("inf")


def waiting(row):
    """True while a NEW entry's picture is still being made. A replacement is never
    held: its entry is in the list already."""
    return (row.get("published_at") == row.get("updated_at") and studio.available() and not settled(row)
            and 0 <= _age_min(row.get("published_at")) < studio.settings()["hold_min"])


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def _job(row, document, after):
    def run():
        try:
            png = studio.make(row.get("title") or "", studio.text_of(document), extra=row.get("summary") or "")
            _write(_path(row, "png" if png else "none"), png or b"")
        except Exception as exc:  # noqa: BLE001 -- never the entry's problem
            _degrade.degraded(AREA, detail=_trace.where("making an entry's picture", exc), exc_info=False)
        finally:
            after()
    return run


def ensure(store, after):
    """Start a picture for each draft, and each entry published within the hold,
    that has none, and drop pictures no document uses. ``after`` runs when each one
    is settled. Safe to call at any time."""
    try:
        drafts, entries = store.drafts(), store.entries()
        if studio.available():
            for row, read in [(d, lambda d=d: store.draft_html(d["id"])) for d in drafts] + [
                    (e, lambda e=e: store.entry_html(e["slug"])) for e in entries
                    if _age_min(e.get("updated_at")) < studio.settings()["hold_min"]]:
                if _path(row, "png") is None or settled(row) or worker.busy(f"blog:{row['digest']}"):
                    continue
                document = read()
                if document:
                    worker.submit(f"blog:{row['digest']}", _job(row, document, after))
        used = {row.get("digest") for row in drafts + entries}
        for path in _folder().glob("*.*") if _folder().is_dir() else ():
            if _DIGEST.match(path.stem) and path.suffix in (".png", ".none") and path.stem not in used:
                path.unlink(missing_ok=True)
    except Exception as exc:  # noqa: BLE001
        _degrade.degraded(AREA, detail=_trace.where("starting entry pictures", exc), exc_info=False)
