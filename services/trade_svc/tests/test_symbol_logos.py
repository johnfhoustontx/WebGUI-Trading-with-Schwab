"""Company logos for the Symbol Snapshot: found by the pictures package, shrunk
and put on the bus for Tier 1, which may not import that package."""
import base64
import io

import pytest
from PIL import Image

from services.trade_svc import symbol_logos as sl
from services.trade_svc import symbol_profile_store as store
from shared import symbol_snapshot_config as cfg
from shared.bus import Bus


def _png(width, height):
    buf = io.BytesIO()
    Image.new("RGBA", (width, height), (200, 30, 30, 255)).save(buf, format="PNG")
    return buf.getvalue()


@pytest.fixture
def world(tmp_path, monkeypatch):
    conn = store.init_db(tmp_path / "profile.db")
    for sym, kind in (("TSLA", "stock"), ("NVDA", "stock"), ("SPY", "fund"),
                      ("$SPX", "index")):
        store.put_profile(conn, sym, {"kind": kind}, "2026-12-28")
    monkeypatch.setattr(cfg, "load", lambda: {})
    monkeypatch.setattr(sl, "FILES", tmp_path / "logo_files")
    asked = []

    def find(symbol):
        asked.append(symbol)
        return _png(500, 250) if symbol == "TSLA" else None
    monkeypatch.setattr(sl, "_find", find)
    yield Bus(), conn, asked
    store.close_db(conn)


def test_shrink_fits_the_longest_side_and_keeps_the_shape():
    out = sl.shrink(_png(500, 250), 96)
    with Image.open(io.BytesIO(out)) as im:
        assert im.size == (96, 48) and im.format == "PNG"


def test_shrink_never_enlarges_and_refuses_what_is_not_a_picture():
    with Image.open(io.BytesIO(sl.shrink(_png(40, 20), 96))) as im:
        assert im.size == (40, 20)
    assert sl.shrink(b"not a picture", 96) is None
    assert sl.shrink(None, 96) is None


def test_refresh_publishes_each_found_logo_and_the_list(world):
    bus, conn, asked = world
    assert sl.refresh(bus, conn, ["TSLA", "NVDA", "SPY", "$SPX"]) == 1
    assert asked == ["TSLA", "NVDA"]                 # stocks only
    payload = bus.cache_get(sl.key("TSLA")).payload
    with Image.open(io.BytesIO(base64.b64decode(payload["png"]))) as im:
        assert max(im.size) == 96
    assert bus.cache_get(sl.key("NVDA")) is None
    assert bus.cache_get(sl.LIST_KEY).payload == {"symbols": ["TSLA"]}


def test_an_unchanged_logo_bumps_no_version(world):
    bus, conn, _ = world
    sl.refresh(bus, conn, ["TSLA"])
    before = (bus.cache_version(sl.key("TSLA")), bus.cache_version(sl.LIST_KEY))
    sl.refresh(bus, conn, ["TSLA"])
    assert (bus.cache_version(sl.key("TSLA")),
            bus.cache_version(sl.LIST_KEY)) == before


def test_a_lookup_that_raises_costs_one_symbol(world, monkeypatch):
    bus, conn, _ = world

    def find(symbol):
        if symbol == "NVDA":
            raise RuntimeError("boom")
        return _png(100, 100)
    monkeypatch.setattr(sl, "_find", find)
    assert sl.refresh(bus, conn, ["NVDA", "TSLA"]) == 1
    assert bus.cache_get(sl.LIST_KEY).payload == {"symbols": ["TSLA"]}


def test_switched_off_logos_publish_an_empty_list(world, monkeypatch):
    bus, conn, asked = world
    monkeypatch.setattr(cfg, "load", lambda: {"logos": {"enabled": False}})
    assert sl.refresh(bus, conn, ["TSLA"]) == 0
    assert asked == []
    assert bus.cache_get(sl.LIST_KEY).payload == {"symbols": []}


def test_a_lookup_that_went_to_the_network_is_followed_by_a_pause(world, monkeypatch):
    """Seen on prod: 129 lookups back to back and Wikimedia refused 93."""
    bus, conn, _ = world
    monkeypatch.setattr(cfg, "load", lambda: {"logos": {"pause_sec": 7}})
    clock = iter([0.0, 0.01, 10.0, 12.5])          # TSLA from disk, NVDA fetched
    monkeypatch.setattr(sl, "_monotonic", lambda: next(clock))
    slept = []
    sl.refresh(bus, conn, ["TSLA", "NVDA"], sleep=slept.append)
    assert slept == [7]


# ── the owner's files and the companies' own icons ──────────────────────────

def _size(bus, symbol):
    raw = base64.b64decode(bus.cache_get(sl.key(symbol)).payload["png"])
    with Image.open(io.BytesIO(raw)) as im:
        return im.size


def test_a_supplied_file_comes_before_every_lookup(world):
    bus, conn, asked = world
    sl.FILES.mkdir()
    (sl.FILES / "NVDA.png").write_bytes(_png(60, 30))
    assert sl.refresh(bus, conn, ["NVDA"]) == 1
    assert asked == [] and _size(bus, "NVDA") == (60, 30)


def test_the_shipped_files_are_pictures():
    folder = sl.pathlib.Path(sl.__file__).with_name("logo_files")
    names = sorted(p.stem for p in folder.glob("*.png"))
    assert names == ["COHR", "NVDA"]
    for name in names:
        assert sl.shrink((folder / f"{name}.png").read_bytes(), 96), name


def test_a_company_with_a_site_gets_its_own_icon_and_no_lookup(world, monkeypatch):
    bus, conn, asked = world
    monkeypatch.setattr(cfg, "load", lambda: {
        "logos": {"sites": ["NVDA https://example.test/i.png"]}})
    got = []
    monkeypatch.setattr(sl, "_get", lambda url: got.append(url) or _png(180, 180))
    slept = []
    sl.refresh(bus, conn, ["NVDA"], sleep=slept.append)
    assert got == ["https://example.test/i.png"] and asked == [] and slept == []
    assert _size(bus, "NVDA") == (96, 96)


def test_an_icon_that_cannot_be_fetched_keeps_the_one_on_the_bus(world, monkeypatch):
    bus, conn, _ = world
    monkeypatch.setattr(cfg, "load", lambda: {
        "logos": {"sites": ["NVDA https://example.test/i.png"]}})
    monkeypatch.setattr(sl, "_get", lambda url: _png(50, 50))
    sl.refresh(bus, conn, ["NVDA"])

    def down(url):
        raise sl.requests.ConnectionError("down")
    monkeypatch.setattr(sl, "_get", down)
    assert sl.refresh(bus, conn, ["NVDA"]) == 1 and _size(bus, "NVDA") == (50, 50)
