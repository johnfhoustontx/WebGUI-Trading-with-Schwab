"""A logo is used only when Wikidata lists the same ticker and the file is free."""
import io
import json

import pytest
import requests
from PIL import Image

from services.pictures import logos


def _png(size=(80, 40)):
    buf = io.BytesIO()
    Image.new("RGBA", size, (200, 0, 0, 255)).save(buf, "PNG")
    return buf.getvalue()


def _entity(ticker="CMCSA", exchange="Q82059", ended=False, file="Comcast.svg"):
    val = lambda v: {"datavalue": {"value": v}}      # noqa: E731
    q = {"P249": [val(ticker)]}
    if ended:
        q["P582"] = [val("2020")]
    return {"labels": {"en": {"value": "Comcast"}}, "claims": {
        "P414": [{"mainsnak": val({"id": exchange}), "qualifiers": q}],
        "P154": [{"mainsnak": val(file)}]}}


@pytest.fixture
def web(monkeypatch, tmp_path):
    state = {"entity": _entity(), "licence": "Public domain", "calls": 0,
             "thumb": "https://thumb.wikimedia.org/x.png"}
    monkeypatch.setattr(logos, "_folder", lambda: tmp_path)
    monkeypatch.setattr(logos, "_listed", lambda: {"CMCSA": "Comcast Corporation Class A Common Stock",
                                                   "HD": "Home Depot Inc. (The) Common Stock"})

    def get(url, **p):
        state["calls"] += 1
        if state.get("down"):
            raise requests.ConnectionError("down")
        if p["action"] == "wbsearchentities":
            return {"search": [{"id": "Q1"}]}
        if p["action"] == "wbgetentities":
            return {"entities": {"Q1": state["entity"]}}
        return {"query": {"pages": {"1": {"imageinfo": [{
            "thumburl": state["thumb"], "extmetadata": {"LicenseShortName": {"value": state["licence"]}}}]}}}}

    class Answer:
        raw = type("R", (), {"read": lambda self, n, decode_content: _png()})()

        def raise_for_status(self):
            pass
    monkeypatch.setattr(logos, "_get", get)
    monkeypatch.setattr(logos.requests, "get", lambda url, **k: Answer())
    return state


def test_a_matching_free_logo_is_found_and_kept(web):
    png, name = logos.identity("CMCSA", now=1000.0)
    assert png.startswith(b"\x89PNG") and name == "Comcast"
    before = web["calls"]
    assert logos.logo("CMCSA", now=2000.0) == png
    assert web["calls"] == before                       # from the folder


@pytest.mark.parametrize("entity", [
    _entity(ticker="CMCSK"), _entity(exchange="Q999"), _entity(ended=True), _entity(file=None)])
def test_another_companys_logo_is_never_used(web, entity):
    web["entity"] = entity
    assert logos.logo("CMCSA", now=1000.0) is None


@pytest.mark.parametrize("licence", ["CC BY-SA 4.0", "", "Fair use"])
def test_only_a_free_file_is_used(web, licence):
    web["licence"] = licence
    assert logos.logo("CMCSA", now=1000.0) is None


def test_only_wikimedia_is_downloaded_from(web):
    web["thumb"] = "https://example.test/x.png"
    assert logos.logo("CMCSA", now=1000.0) is None


def test_a_miss_is_remembered_but_an_outage_is_not(web, tmp_path):
    web["down"] = True
    assert logos.logo("CMCSA", now=1000.0) is None
    assert not (tmp_path / "CMCSA.json").exists()
    web.update(down=False, licence="CC BY 4.0")
    assert logos.logo("CMCSA", now=1000.0) is None
    assert json.loads((tmp_path / "CMCSA.json").read_text())["found"] is False
    before = web["calls"]
    logos.logo("CMCSA", now=1000.0 + 86400)
    assert web["calls"] == before
    web["licence"] = "CC0"
    assert logos.logo("CMCSA", now=1000.0 + 30 * 86400)


def test_an_odd_symbol_asks_nothing(web):
    for sym in ("../x", "/ES", "$SPX", "", None, "SPY"):
        assert logos.logo(sym, now=1.0) is None
    assert web["calls"] == 0


def test_plain_names(web):
    assert logos.short_name("CMCSA") == "Comcast"
    assert logos.short_name("HD") == "Home Depot"
    assert logos.short_name("SPY") == "S&P 500 ETF"
    assert logos.short_name("ZZZZ") == ""
