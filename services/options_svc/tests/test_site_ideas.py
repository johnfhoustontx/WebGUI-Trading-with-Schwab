"""Trade ideas published into the static site tree (deploy/site/ideas/)."""
import datetime as dt
import io
import json
from zoneinfo import ZoneInfo

import pytest

from services.options_svc import site_ideas as S

_CT = ZoneInfo("America/Chicago")
NOW = dt.datetime(2026, 9, 29, 14, 36, tzinfo=_CT)


def _png(w=2400, h=1350):
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (22, 24, 38)).save(buf, "PNG")
    return buf.getvalue()


def _idea(symbol="MU", label="Put credit spread", grade="Good"):
    return {"symbol": symbol, "label": label, "grade": grade}


def _entry(time="14:35", day="2026-09-29", symbol="MU"):
    hhmm = time.replace(":", "")
    return {"time": time, "symbol": symbol, "label": "Long call", "grade": "Good",
            "alt": "Trade idea", "img": f"ideas/{day}/{hhmm}-{symbol}.webp",
            "full": f"ideas/{day}/{hhmm}-{symbol}.png"}


# ── names ───────────────────────────────────────────────────────────────────
def test_slug_drops_the_index_sigil_and_anything_unsafe():
    assert S.slug("$SPX") == "SPX"
    assert S.slug("BRK/B") == "BRK-B"
    assert S.slug("") == "trade"


def test_entry_points_at_the_day_folder_and_the_minute():
    e = S.entry("$SPX", "Iron condor", "Strong", "Trade idea: ...", NOW)
    assert e == {"time": "14:36", "symbol": "$SPX", "label": "Iron condor",
                 "grade": "Strong", "alt": "Trade idea: ...",
                 "img": "ideas/2026-09-29/1436-SPX.webp",
                 "full": "ideas/2026-09-29/1436-SPX.png"}


# ── the manifest (pure) ─────────────────────────────────────────────────────
def test_the_first_idea_starts_a_manifest():
    m = S.merge_manifest(None, "2026-09-29", _entry(), 6, "u")
    assert m == {"updated": "u", "days": [{"date": "2026-09-29", "ideas": [_entry()]}]}


def test_ideas_and_days_run_newest_first():
    m = S.merge_manifest(None, "2026-09-28", _entry("10:35", "2026-09-28"), 6, "u")
    m = S.merge_manifest(m, "2026-09-29", _entry("08:35"), 6, "u")
    m = S.merge_manifest(m, "2026-09-29", _entry("09:35", symbol="QQQ"), 6, "u")
    assert [d["date"] for d in m["days"]] == ["2026-09-29", "2026-09-28"]
    assert [i["time"] for i in m["days"][0]["ideas"]] == ["09:35", "08:35"]


def test_a_repost_of_one_slot_replaces_never_duplicates():
    m = S.merge_manifest(None, "2026-09-29", _entry(), 6, "u")
    again = dict(_entry(), grade="Strong")
    m = S.merge_manifest(m, "2026-09-29", again, 6, "u")
    assert m["days"][0]["ideas"] == [again]


def test_only_the_newest_keep_days_days_survive():
    m = None
    for d in range(21, 29):                       # eight posting days
        day = f"2026-09-{d:02d}"
        m = S.merge_manifest(m, day, _entry(day=day), 6, "u")
    assert [d["date"] for d in m["days"]] == [f"2026-09-{d}" for d in range(28, 22, -1)]


@pytest.mark.parametrize("bad", [None, [], "x", {"days": "x"}, {"days": [1, {"date": 5}]},
                                 {"days": [{"date": "2026-09-28", "ideas": "x"}]}])
def test_a_malformed_manifest_is_dropped_not_propagated(bad):
    m = S.merge_manifest(bad, "2026-09-29", _entry(), 6, "u")
    assert m["days"] == [{"date": "2026-09-29", "ideas": [_entry()]}]


def test_malformed_ideas_inside_a_good_day_are_dropped():
    old = {"days": [{"date": "2026-09-28", "ideas": [_entry("10:35", "2026-09-28"), "junk",
                                                     {"time": "x"}]}]}
    m = S.merge_manifest(old, "2026-09-29", _entry(), 6, "u")
    assert m["days"][1]["ideas"] == [_entry("10:35", "2026-09-28")]


# ── publish (disk) ──────────────────────────────────────────────────────────
def test_publish_writes_the_card_a_web_copy_and_the_manifest(tmp_path):
    assert S.publish(_idea(), _png(), "Trade idea: MU", NOW, root=tmp_path) is True
    day = tmp_path / "ideas" / "2026-09-29"
    assert (day / "1436-MU.png").read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    from PIL import Image
    with Image.open(day / "1436-MU.webp") as im:
        assert im.format == "WEBP" and im.size == (1200, 675)
    m = json.loads((tmp_path / "ideas.json").read_text(encoding="utf-8"))
    first = m["days"][0]["ideas"][0]
    assert first["img"] == "ideas/2026-09-29/1436-MU.webp"
    assert first["full"] == "ideas/2026-09-29/1436-MU.png"
    assert first["label"] == "Put credit spread" and first["grade"] == "Good"
    assert m["updated"].startswith("2026-09-29T14:36")


def test_publish_stamps_how_long_the_idea_is_new(tmp_path):
    """The Desk's Trade idea button glows until ``new_until``: decided once,
    here, and read by the page off the same manifest the Trade ideas page draws."""
    assert S.publish(_idea(), _png(), "cap", NOW, root=tmp_path, glow_min=10)
    got = json.loads((tmp_path / "ideas.json").read_text(encoding="utf-8"))
    until = dt.datetime.fromisoformat(got["new_until"])
    assert until.utcoffset() is not None
    assert until == NOW + dt.timedelta(minutes=10)


def test_publish_with_no_glow_stamps_nothing(tmp_path):
    assert S.publish(_idea(), _png(), "cap", NOW, root=tmp_path)
    got = json.loads((tmp_path / "ideas.json").read_text(encoding="utf-8"))
    assert "new_until" not in got


def test_a_refresh_keeps_the_new_window(tmp_path):
    """The Ledger pass rewrites the manifest every half minute; the window the
    post stamped must survive it."""
    assert S.publish(_idea(), _png(), "cap", NOW, root=tmp_path, glow_min=10)
    before = json.loads((tmp_path / "ideas.json").read_text(encoding="utf-8"))["new_until"]
    S.refresh_ledger(lambda: {("MU", "x"): {}}, root=tmp_path, live_sec=30)
    got = json.loads((tmp_path / "ideas.json").read_text(encoding="utf-8"))
    assert got["live_sec"] == 30, "the refresh did not rewrite the manifest"
    assert got["new_until"] == before


def test_a_card_that_cannot_be_converted_still_publishes_as_the_png(tmp_path):
    assert S.publish(_idea(), b"\x89PNG not really", "cap", NOW, root=tmp_path) is True
    m = json.loads((tmp_path / "ideas.json").read_text(encoding="utf-8"))
    first = m["days"][0]["ideas"][0]
    assert first["img"] == first["full"] == "ideas/2026-09-29/1436-MU.png"
    assert not (tmp_path / "ideas" / "2026-09-29" / "1436-MU.webp").exists()


def test_publish_prunes_only_dated_folders_that_fell_out(tmp_path):
    ideas = tmp_path / "ideas"
    for name in ("2026-09-01", "2026-09-28", "keep-me"):
        (ideas / name).mkdir(parents=True)
    (ideas / "notes.txt").write_text("x")
    old = {"days": [{"date": "2026-09-28", "ideas": [_entry("10:35", "2026-09-28")]}]}
    (tmp_path / "ideas.json").write_text(json.dumps(old))
    assert S.publish(_idea(), _png(), "cap", NOW, root=tmp_path, keep_days=2)
    left = sorted(p.name for p in ideas.iterdir())
    assert left == ["2026-09-28", "2026-09-29", "keep-me", "notes.txt"]


def test_publish_never_raises_and_says_false_when_it_cannot_write(tmp_path):
    blocker = tmp_path / "site"
    blocker.write_text("a FILE where the site directory should be")
    assert S.publish(_idea(), _png(), "cap", NOW, root=blocker) is False


def test_publish_defaults_to_the_module_root(tmp_path, monkeypatch):
    monkeypatch.setattr(S, "SITE_ROOT", tmp_path)
    assert S.publish(_idea(), _png(), "cap", NOW)
    assert (tmp_path / "ideas.json").exists()


def test_an_ideas_settlement_close_asks_for_a_series_fetched_now(monkeypatch):
    """AC-101: the result is permanent on the public site, so the close it
    settles on must not be a stored series from before the close."""
    from services.options_svc import compute
    seen = {}

    class _C:
        def _request(self, endpoint, params):
            seen["endpoint"], seen["params"] = endpoint, dict(params)
            return {"candles": []}

    monkeypatch.setattr(compute._proxy, "schwab_client", _C())
    compute.daily_close("SPY", "2026-10-02")
    assert seen["endpoint"] == "/pricehistory"
    assert seen["params"]["maxAge"] == 0


# ── the social card: a JPEG beside the PNG, the card's facts, the view ──────
def _card_idea():
    """A real normalized idea, so the card's facts are the card's own."""
    from services.options_svc import trade_idea as T
    from services.options_svc.tests.test_trade_idea import pcs
    return T.normalize(pcs(type="IC", call_short=775.0, call_long=780.0))


def _first_row(root):
    m = json.loads((root / "ideas.json").read_text(encoding="utf-8"))
    return m, m["days"][0]["ideas"][0]


def test_publish_writes_jpeg_beside_png(tmp_path):
    from PIL import Image
    assert S.publish(_card_idea(), _png(), "cap", NOW, root=tmp_path) is True
    jpg = tmp_path / "ideas" / "2026-09-29" / "1436-SPY.jpg"
    assert jpg.read_bytes()[:3] == b"\xff\xd8\xff"
    with Image.open(jpg) as im:
        assert im.format == "JPEG" and im.size == (2400, 1350)


def test_a_failed_jpeg_leaves_jpg_out_and_the_post_lands(tmp_path):
    assert S.publish(_card_idea(), b"\x89PNG not really", "cap", NOW, root=tmp_path) is True
    _, first = _first_row(tmp_path)
    assert "jpg" not in first and first["full"].endswith(".png")
    assert not (tmp_path / "ideas" / "2026-09-29" / "1436-SPY.jpg").exists()


def test_manifest_row_has_jpg_shape_and_card(tmp_path):
    from services.options_svc import trade_idea_card as C
    idea = _card_idea()
    S.publish(idea, _png(2400, 1260), "cap", NOW, root=tmp_path)
    _, first = _first_row(tmp_path)
    assert first["jpg"] == "ideas/2026-09-29/1436-SPY.jpg"
    assert first["shape"] == "wide"
    assert first["card"] == json.loads(json.dumps(C.card_facts(idea)))
    assert set(first["card"]) == set(C.CARD_FIELDS)


def test_shape_is_wide_only_for_the_new_card_size(tmp_path):
    S.publish(_card_idea(), _png(2400, 1350), "cap", NOW, root=tmp_path)
    assert "shape" not in _first_row(tmp_path)[1]


def test_a_card_facts_failure_keeps_the_shape_and_drops_the_facts(tmp_path, monkeypatch):
    from services.options_svc import trade_idea_card as C

    def boom(idea):
        raise RuntimeError("facts")
    monkeypatch.setattr(C, "card_facts", boom)
    assert S.publish(_card_idea(), _png(2400, 1260), "cap", NOW, root=tmp_path) is True
    first = _first_row(tmp_path)[1]
    assert first["shape"] == "wide" and "card" not in first
    assert first["jpg"].endswith(".jpg")


def test_ref_re_accepts_jpg():
    assert S._REF_RE.match("ideas/2026-09-29/1436-SPY.jpg")
    assert not S._REF_RE.match("ideas/2026-09-29/1436-SPY.gif")
    ok = dict(_entry(), jpg="ideas/2026-09-29/1435-MU.jpg")
    old = {"days": [{"date": "2026-09-29", "ideas": [ok]}]}
    assert S.merge_manifest(old, "2026-09-29", _entry("15:35"), 6, "u")["days"][0][
        "ideas"][1]["jpg"] == "ideas/2026-09-29/1435-MU.jpg"


def test_card_rows_from_manifest(tmp_path):
    import repo_paths
    S.publish(_card_idea(), _png(), "Trade idea: SPY", NOW, root=tmp_path)
    manifest, _ = _first_row(tmp_path)
    (row,) = S.card_rows(manifest)
    ideas = f"https://{repo_paths.SITE_HOST}/ideas.html"        # it has no page of its own
    assert f"\n\n{ideas}\n$SPY" in row.pop("x_text")
    assert "Full trade on our website. The address is on the picture.\n\n#SPY" in row.pop("meta_text")
    assert [row] == [{
        "key": "idea:2026-09-29-1436-SPY", "kind": "idea",
        "at": "2026-09-29T14:36:00-05:00", "title": "SPY Iron Condor",
        "caption": "Trade idea: SPY", "link": f"https://{repo_paths.SITE_HOST}/ideas.html",
        "png": "ideas/2026-09-29/1436-SPY.png", "jpg": "ideas/2026-09-29/1436-SPY.jpg",
        "listed": False}]


def test_card_rows_link_the_trades_own_page():
    import repo_paths
    row = dict(_entry("10:35", "2026-11-10"), jpg="ideas/2026-11-10/1035-MU.jpg",
               page="t/2026-11-10-1035-MU/")
    (out,) = S.card_rows({"days": [{"date": "2026-11-10", "ideas": [row]}]})
    assert f"https://{repo_paths.SITE_HOST}/t/2026-11-10-1035-MU/" in out["x_text"]
    assert "https://" not in out["meta_text"]


def test_card_rows_skip_old_rows_without_jpg():
    old = {"days": [{"date": "2026-11-10", "ideas": [_entry("10:35", "2026-11-10")]}]}
    assert S.card_rows(old) == []
    assert S.card_rows(None) == [] and S.card_rows({"days": "x"}) == []


def test_card_rows_are_listed_from_the_config_date():
    row = dict(_entry("10:35", "2026-11-10"), jpg="ideas/2026-11-10/1035-MU.jpg",
               posted=None)
    out = S.card_rows({"days": [{"date": "2026-11-10", "ideas": [row]}]})
    assert out[0]["at"] == "2026-11-10T10:35:00" and out[0]["listed"] is True


class _CardBus:
    def __init__(self):
        self.sets = []

    def cache_set(self, key, payload, **kw):
        self.sets.append((key, payload, kw))
        return 1


def test_publish_idea_cards_writes_the_view(tmp_path, monkeypatch):
    from services.options_svc import handlers
    from shared.notify import switches
    monkeypatch.setattr(S, "SITE_ROOT", tmp_path)
    monkeypatch.setattr(switches, "site_settings", lambda: {"trade_ideas": True, "keep_days": 6})
    S.publish(_card_idea(), _png(), "cap", NOW, root=tmp_path)
    bus = _CardBus()
    assert handlers.publish_idea_cards(bus) is None
    key, payload, kw = bus.sets[0]
    assert key == "cache:options:social_cards"
    assert payload["site_enabled"] is True and len(payload["cards"]) == 1
    assert kw["skip_unchanged"] is True and not kw.get("event")


def test_publish_idea_cards_with_site_off(tmp_path, monkeypatch):
    from services.options_svc import handlers
    from shared.notify import switches
    monkeypatch.setattr(S, "SITE_ROOT", tmp_path)
    monkeypatch.setattr(switches, "site_settings", lambda: {"trade_ideas": False, "keep_days": 6})
    S.publish(_card_idea(), _png(), "cap", NOW, root=tmp_path)
    bus = _CardBus()
    handlers.publish_idea_cards(bus)
    assert bus.sets[0][1] == {"cards": [], "site_enabled": False}


def test_publish_idea_cards_never_raises(tmp_path, monkeypatch):
    from services.options_svc import handlers

    class _Boom:
        def cache_set(self, *a, **k):
            raise RuntimeError("redis down")
    monkeypatch.setattr(S, "SITE_ROOT", tmp_path)
    assert handlers.publish_idea_cards(_Boom()) is None
    assert handlers.publish_idea_cards(None) is None


# ── the trade's own page (trade_pages.py) ───────────────────────────────────

def _site(tmp_path):
    import pathlib
    import shutil
    import repo_paths
    shutil.copy(pathlib.Path(repo_paths.SITE_ROOT) / "ideas.html", tmp_path / "ideas.html")
    return tmp_path


def test_publish_writes_the_trade_page(tmp_path):
    from services.options_svc import trade_pages as P
    root = _site(tmp_path)
    assert S.publish(_card_idea(), _png(2400, 1260), "cap", NOW, root=root)
    _, row = _first_row(root)
    pid = P.page_id(row)
    assert row["page"] == f"t/{pid}/"
    assert (root / "t" / pid / "index.html").is_file()
    assert P.open_ids(root) == [pid]
    assert S.page_address(row, root) == P.address(pid)
    assert P.address(pid) in (root / "t" / "sitemap.txt").read_text(encoding="utf-8")


def test_a_page_failure_still_publishes(tmp_path, monkeypatch):
    from services.options_svc import trade_pages as P
    root = _site(tmp_path)
    monkeypatch.setattr(P, "write", lambda *a, **k: None)
    assert S.publish(_card_idea(), _png(2400, 1260), "cap", NOW, root=root)
    _, row = _first_row(root)
    assert "page" not in row
    assert S.page_address(row, root) is None


def test_prune_never_touches_pages(tmp_path):
    from services.options_svc import trade_pages as P
    root = _site(tmp_path)
    first = None
    for n in range(7):
        when = NOW + dt.timedelta(days=n)
        assert S.publish(_card_idea(), _png(2400, 1260), "cap", when, root=root, keep_days=6)
        if first is None:
            first = P.page_id(_first_row(root)[1])
    assert not (root / "ideas" / f"{NOW:%Y-%m-%d}").exists()
    assert (root / "t" / first / "index.html").is_file()


def test_startup_writes_the_page_sitemaps(tmp_path, monkeypatch):
    """robots.txt names t/sitemap.txt from the first promote; it must exist,
    empty, before the first page does."""
    from services.options_svc import handlers
    monkeypatch.setattr(S, "SITE_ROOT", tmp_path)
    handlers.write_site_sitemaps()
    assert (tmp_path / "t" / "sitemap.txt").read_text(encoding="utf-8") == ""
    assert (tmp_path / "r" / "sitemap.txt").read_text(encoding="utf-8") == ""
