"""The Symbol Snapshot board's routes: the document and its data."""
import time

import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

import bus_client
from shared.bus import Bus
from shared.bus.client import reset_fake_bus
import snapshot_routes as routes
from pages import snapshot_facts as sn
from test_snapshot_facts import _views


@pytest.fixture
def empty(monkeypatch):
    """A fresh fake bus behind ``bus_client``, and none of its process caches:
    ``read_shared`` keeps a parse per VERSION, and a new bus starts at 1 again."""
    reset_fake_bus()
    bus = Bus(fake=True)
    monkeypatch.setattr(bus_client, "_bus", bus)
    bus_client._shared.clear()
    routes._built.clear()
    yield bus
    bus_client._shared.clear()
    routes._built.clear()


@pytest.fixture
def seeded(empty):
    for view, payload in _views().items():
        if payload is not None:
            empty.cache_set(f"cache:{view}", payload)
    return empty


def _client(public=False, base="/symbol"):
    app = FastAPI()
    routes.register(app, base=base, public=public)
    return TestClient(app)


def test_payload_carries_the_board_its_graphics_and_fragments(seeded):
    p = routes.payload("TSLA", None, public=False)
    assert p["state"] == "ok" and p["symbol"] == "TSLA"
    assert set(p["svg"]) == {"stage", "left", "gauge", "spheres"}
    assert all(s.startswith("<svg") for s in p["svg"].values())
    assert "metrics" in p["html"] and p["ver"]
    assert p["scene"] is None


def test_a_board_with_a_terrain_sends_a_scene_and_no_stage_drawing(seeded):
    step = (452.5 - 334.5) / 40
    net = [9e6 if abs(334.5 + (k + 0.5) * step - 400.0) < 3 else 0.0 for k in range(40)]
    seeded.cache_set("cache:options:gamma_terrain:TSLA", {
        "symbol": "TSLA", "lo": 334.5, "hi": 452.5, "ts": time.time(),
        "rows": [{"exp": "2027-01-08", "dte": 4, "net": net},
                 {"exp": "2027-01-15", "dte": 11, "net": net}]})
    p = routes.payload("TSLA", None, public=False)
    assert p["scene"]["grid"]["marks"] and p["svg"]["stage"] == ""
    assert all(s.startswith("<svg") for k, s in p["svg"].items() if k != "stage")
    import json
    json.dumps(p["scene"], allow_nan=False)


def test_lower_case_is_the_same_board(seeded):
    a, b = routes.payload("tsla", None, public=False), routes.payload("TSLA", None, public=False)
    a.pop("as_of"), b.pop("as_of")
    assert a == b


def test_an_unchanged_version_builds_nothing(seeded, monkeypatch):
    """Two shared reads (each parsed once per version for the whole process):
    the matrix, for the held set, and the collector's status, for its AGE (a
    clock, not a version). No per-symbol view, and no board."""
    first = routes.payload("TSLA", None, public=False)
    reads, real = [], routes._read
    monkeypatch.setattr(routes, "_read", lambda view: reads.append(view) or real(view))
    again = routes.payload("TSLA", first["ver"], public=False)
    assert again == {"ver": first["ver"], "unchanged": True}
    assert set(reads) == {sn.MATRIX, sn.GEX_STATUS}


def test_an_open_board_turns_stale_when_the_collector_stops(seeded, monkeypatch):
    """No view moves when the collector dies: the clock does. An open board
    must then be sent the board that withholds its walls."""
    from pages import symbol as sp
    # The seed's own reading has a fixed date, and the route reads the real clock.
    seeded.cache_set("cache:options:gex_status", {"last_ts": time.time() - 20})
    first = routes.payload("TSLA", None, public=False)
    assert first["stage"]["state"] == "live"
    monkeypatch.setattr(sp, "gex_freshness", lambda view: sp.STOPPED)
    again = routes.payload("TSLA", first["ver"], public=False)
    assert "unchanged" not in again and again["stage"]["state"] == "stale"
    assert routes.payload("TSLA", again["ver"], public=False).get("unchanged") is True


def test_a_board_is_built_once_per_version_whoever_asks(seeded, monkeypatch):
    built = []
    real = sn.board
    monkeypatch.setattr(sn, "board", lambda *a, **k: built.append(a[0]) or real(*a, **k))
    a = routes.payload("TSLA", None, public=False)
    b = routes.payload("TSLA", None, public=False)
    assert built == ["TSLA"] and a == b
    seeded.cache_set("cache:market:held_quotes", {"quotes": {"TSLA": {
        "last": 402.0, "change": 12.66, "change_pct": 3.2}}})
    routes.payload("TSLA", None, public=False)
    assert built == ["TSLA", "TSLA"]
    assert len(routes._built) <= routes.BUILT_KEEP


def test_a_new_version_is_a_new_board(seeded):
    first = routes.payload("TSLA", None, public=False)
    seeded.cache_set("cache:market:held_quotes", {"quotes": {"TSLA": {
        "last": 401.0, "change": 11.66, "change_pct": 2.99}}})
    again = routes.payload("TSLA", first["ver"], public=False)
    assert again["ver"] != first["ver"] and again["header"]["price"] == "$401.00"


@pytest.mark.parametrize("raw", ["../etc", "X" * 200, "", None, "TSLA:x", "TSLA*",
                                 "TS LA", "cache:options:matrix"])
def test_a_string_that_is_not_a_ticker_touches_nothing(seeded, raw, monkeypatch):
    touched = []
    monkeypatch.setattr(routes, "_versions", lambda views: touched.append(views) or {})
    monkeypatch.setattr(routes, "_read", lambda view: touched.append(view))
    p = routes.payload(raw, None, public=False)
    assert p["state"] == "not_covered" and "svg" not in p and touched == []


@pytest.mark.parametrize("raw", ["NOPE", "$VIX"])
def test_a_ticker_the_app_does_not_hold_reads_only_the_matrix(seeded, raw, monkeypatch):
    read = []
    real = routes._read
    monkeypatch.setattr(routes, "_read", lambda view: read.append(view) or real(view))
    p = routes.payload(raw, None, public=False)
    assert p["state"] == "not_covered" and "svg" not in p
    assert set(read) <= {sn.MATRIX, sn.GEX_STATUS} and sn.MATRIX in read
    assert routes.payload(raw, p["ver"], public=False) == {"ver": p["ver"],
                                                           "unchanged": True}


def test_a_cold_bus_answers_cold_never_not_covered(empty):
    """With no matrix nothing says the symbol is NOT held: say the feed is
    cold, and turn into the board when it arrives."""
    p = routes.payload("TSLA", None, public=False)
    assert p["state"] == "cold" and "svg" not in p
    for view, payload in _views().items():
        if payload is not None:
            empty.cache_set(f"cache:{view}", payload)
    assert routes.payload("TSLA", p["ver"], public=False)["state"] == "ok"


def test_the_three_routes(seeded):
    client = _client()
    page = client.get("/symbol/board", params={"symbol": "tsla"})
    assert page.status_code == 200 and "text/html" in page.headers["content-type"]
    assert "/symbol/board/data?symbol=TSLA" in page.text
    assert "/static/snapshot/bull.webp" in page.text
    data = client.get("/symbol/board/data", params={"symbol": "TSLA"})
    assert data.status_code == 200 and data.json()["state"] == "ok"
    assert data.headers["cache-control"] == "no-store"
    same = client.get("/symbol/board/data",
                      params={"symbol": "TSLA", "ver": data.json()["ver"]})
    assert same.json() == {"ver": data.json()["ver"], "unchanged": True}


def test_the_document_never_echoes_a_hostile_symbol(seeded):
    page = _client().get("/symbol/board", params={"symbol": '"><script>alert(1)</script>'})
    assert page.status_code == 200
    assert "alert(1)" not in page.text and page.text.count("<script") == 1


def test_the_public_base_is_its_own_address(seeded):
    client = _client(public=True, base="/ticker")
    page = client.get("/ticker/board", params={"symbol": "TSLA"})
    assert "/ticker/board/data?symbol=TSLA" in page.text
    assert client.get("/ticker/board/data", params={"symbol": "TSLA"}).json()["state"] == "ok"
    assert client.get("/symbol/board").status_code == 404


def test_the_views_read_are_the_board_s_own_and_nothing_else(seeded, monkeypatch):
    asked = []
    real = routes._read
    monkeypatch.setattr(routes, "_read", lambda view: asked.append(view) or real(view))
    routes.payload("TSLA", None, public=True)
    assert set(asked) <= set(sn.views("TSLA", public=True))
    assert not [v for v in asked if "paper" in v or "news" in v or "dossier" in v
                or "xfeed" in v]


# ── the logo ────────────────────────────────────────────────────────────────

PNG = b"\x89PNG\r\n\x1a\n" + b"pretend picture"


@pytest.fixture
def with_logo(seeded):
    import base64
    seeded.cache_set("cache:trade:symbol_logos", {"symbols": ["TSLA", "NVDA"]})
    seeded.cache_set("cache:trade:symbol_logo:TSLA",
                     {"png": base64.b64encode(PNG).decode("ascii")})
    seeded.cache_set("cache:trade:symbol_logo:NVDA", {"png": "@@not base64@@"})
    return seeded


def test_the_logo_route_serves_the_stored_picture(with_logo):
    for public, base in ((False, "/symbol"), (True, "/ticker")):
        r = _client(public=public, base=base).get(f"{base}/logo?symbol=tsla")
        assert r.status_code == 200 and r.content == PNG
        assert r.headers["content-type"] == "image/png"
        assert "max-age" in r.headers["cache-control"]


@pytest.mark.parametrize("symbol", ["AAPL", "NVDA", "", "../etc", "$SPX",
                                    "TSLA:x", "a" * 40])
def test_the_logo_route_is_a_404_for_anything_else(with_logo, symbol):
    r = _client().get("/symbol/logo", params={"symbol": symbol})
    assert r.status_code == 404 and r.content == b""


def test_a_symbol_off_the_logo_list_reads_no_view_of_its_own(with_logo, monkeypatch):
    read = []
    real = routes._read

    def spy(view):
        read.append(view)
        return real(view)
    monkeypatch.setattr(routes, "_read", spy)
    assert routes.logo_png("AAPL") is None
    assert read == ["trade:symbol_logos"]


def test_the_document_is_given_its_symbols_logo_address(seeded):
    html = _client(base="/ticker", public=True).get("/ticker/board?symbol=tsla").text
    assert '"/ticker/logo?symbol=TSLA"' in html
