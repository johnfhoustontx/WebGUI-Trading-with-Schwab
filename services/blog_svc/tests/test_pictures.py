"""An entry's picture: made from the draft, used by the card, and what waits for it."""
import datetime as dt
import json

import pytest

from services.blog_svc import card as card_mod
from services.blog_svc import handlers, pictures
from services.blog_svc import sitewriter as sw
from services.blog_svc import store as store_mod
from shared import blog_inbox

DOC = "<!doctype html><html><head><title>Chips</title></head><body><p>Chips fell 4.74%.</p></body></html>"


def _png(colour=(10, 80, 160)):
    import io
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (2400, 1260), colour).save(buf, "PNG")
    return buf.getvalue()


@pytest.fixture
def studio(monkeypatch, tmp_path):
    """Pictures on, jobs held in a dict, ``make`` scripted."""
    got = {"jobs": {}, "png": _png(), "asked": []}
    monkeypatch.setattr(pictures, "_folder", lambda: tmp_path / "pictures")
    monkeypatch.setattr(pictures.studio, "available", lambda: True)
    monkeypatch.setattr(pictures.studio, "make",
                        lambda title, text, **k: got["asked"].append((title, text)) or got["png"])
    monkeypatch.setattr(pictures.worker, "busy", lambda key: key in got["jobs"])
    monkeypatch.setattr(pictures.worker, "submit", lambda key, fn: got["jobs"].setdefault(key, fn))
    return got


@pytest.fixture
def store():
    with store_mod.Store() as s:
        yield s


def _now(minutes=0):
    return (dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=minutes)).isoformat()


def _draft(store, slug="chips", html=DOC, revises=None):
    draft = {"id": blog_inbox.new_id(), "source": "upload", "revises": revises, "slug": slug,
             "title": "Chips fall", "summary": "Why", "tags": ["chips"], "removed": {},
             "font_links": [], "font_note": "", "received_at": _now()}
    store.add_draft(draft, html, {})
    return draft["id"]


def _publish(store, draft_id, minutes=0, slug="chips"):
    return store.publish(draft_id, {"slug": slug, "title": "Chips fall", "summary": "Why", "tags": ["chips"]},
                         _now(minutes))


def _listed():
    return [e["slug"] for e in json.loads((sw.SITE_ROOT / "blog.json").read_text(encoding="utf-8"))["entries"]]


def _run(studio):
    for key in list(studio["jobs"]):
        studio["jobs"].pop(key)()


def test_a_draft_starts_its_picture_and_the_entry_uses_it(studio, store):
    did = _draft(store)
    settled = []
    pictures.ensure(store, lambda: settled.append(1))
    pictures.ensure(store, lambda: settled.append(1))           # asked twice, made once
    assert len(studio["jobs"]) == 1
    _run(studio)
    assert settled == [1] and "Chips fell 4.74%." in studio["asked"][0][1]
    entry = _publish(store, did)
    assert pictures.picture(entry) == studio["png"] and not pictures.waiting(entry)
    assert sw.rebuild(None, store, _now())["ok"]
    assert (sw.SITE_ROOT / "blog" / "chips" / "card.png").read_bytes() == studio["png"]
    assert _listed() == ["chips"]


def test_a_new_entry_is_up_at_once_but_listed_with_its_picture(studio, store):
    entry = _publish(store, _draft(store))
    pictures.ensure(store, lambda: None)
    assert pictures.waiting(entry)
    assert sw.rebuild(None, store, _now())["ok"]
    assert (sw.SITE_ROOT / "blog" / "chips" / "index.html").is_file()
    assert _listed() == [] and sw.card_rows(None, store) == []
    _run(studio)
    sw.rebuild(None, store, _now())
    assert _listed() == ["chips"] and len(sw.card_rows(None, store)) == 1


def test_when_no_picture_passes_the_plain_card_is_used(studio, store, monkeypatch):
    studio["png"] = None
    plain = _png((1, 2, 3))
    monkeypatch.setattr(card_mod, "render_blog_card", lambda row: plain)
    entry = _publish(store, _draft(store))
    pictures.ensure(store, lambda: None)
    _run(studio)
    assert pictures.settled(entry) and pictures.picture(entry) is None
    sw.rebuild(None, store, _now())
    assert _listed() == ["chips"]
    assert (sw.SITE_ROOT / "blog" / "chips" / "card.png").read_bytes() == plain
    pictures.ensure(store, lambda: None)
    assert not studio["jobs"]                                   # not tried again


def test_an_entry_never_waits_past_the_hold(studio, store):
    entry = _publish(store, _draft(store), minutes=pictures.studio.settings()["hold_min"] + 1)
    assert not pictures.waiting(entry)
    pictures.ensure(store, lambda: None)
    assert not studio["jobs"]                                   # an older entry keeps its card


def test_a_replacement_never_leaves_the_list(studio, store):
    _publish(store, _draft(store), minutes=30)
    new = _publish(store, _draft(store, html=DOC.replace("4.74", "5.10"), revises="chips"))
    assert new["published_at"] != new["updated_at"] and not pictures.waiting(new)
    pictures.ensure(store, lambda: None)
    assert len(studio["jobs"]) == 1                             # but it gets a picture of its own


def test_pictures_off_changes_nothing(studio, store, monkeypatch):
    monkeypatch.setattr(pictures.studio, "available", lambda: False)
    entry = _publish(store, _draft(store))
    pictures.ensure(store, lambda: None)
    assert not studio["jobs"] and not pictures.waiting(entry)
    assert pictures.card_digest(entry) == card_mod.digest(entry)


def test_a_picture_nothing_uses_is_dropped(studio, store):
    did = _draft(store)
    pictures.ensure(store, lambda: None)
    _run(studio)
    folder = pictures._folder()
    assert len(list(folder.glob("*.png"))) == 1
    (folder / "notes.png").write_bytes(b"not ours")
    store.discard(did)
    pictures.ensure(store, lambda: None)
    assert [p.name for p in folder.glob("*")] == ["notes.png"]


def test_a_maker_that_breaks_never_reaches_the_command(studio, store, monkeypatch):
    monkeypatch.setattr(pictures.studio, "make", lambda *a, **k: 1 / 0)
    entry = _publish(store, _draft(store))
    settled = []
    pictures.ensure(store, lambda: settled.append(1))
    _run(studio)
    assert settled == [1] and not pictures.settled(entry)       # tried again later


def test_the_publish_answer_says_the_list_is_waiting():
    assert "picture" in handlers.MESSAGES["published_picture"]
