"""The Symbol Snapshot board's routes: the document and its data."""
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
    yield bus
    bus_client._shared.clear()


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


def test_lower_case_is_the_same_board(seeded):
    a, b = routes.payload("tsla", None, public=False), routes.payload("TSLA", None, public=False)
    a.pop("as_of"), b.pop("as_of")
    assert a == b


def test_an_unchanged_version_reads_no_payload(seeded, monkeypatch):
    first = routes.payload("TSLA", None, public=False)
    reads = []
    monkeypatch.setattr(routes, "_read", lambda view: reads.append(view))
    again = routes.payload("TSLA", first["ver"], public=False)
    assert again == {"ver": first["ver"], "unchanged": True} and reads == []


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
    assert read == [sn.MATRIX]
    assert routes.payload(raw, p["ver"], public=False) == {"ver": p["ver"],
                                                           "unchanged": True}


def test_a_cold_bus_answers_not_covered_and_does_not_raise(empty):
    assert routes.payload("TSLA", None, public=False)["state"] == "not_covered"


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
