"""The Symbol Snapshot board's routes, for either origin.

``register(app, base=..., public=...)`` adds two GET routes under ``base``
(``/symbol`` on the app, ``/ticker`` on the website):

* ``{base}/board?symbol=``: the board's document (``pages/snapshot_doc.py``);
* ``{base}/board/data?symbol=&ver=``: its figures as JSON. The answer carries a
  version built from the ``:ver`` counters of the views it read; a poll that
  sends the version it already has gets ``{"unchanged": true}`` and no payload
  is read.

The pictures and typefaces are files under ``/static/snapshot``, which both
origins already serve.

⚠ ``symbol`` is typed by a stranger on the website. It goes through
``shared.symbols.clean_symbol`` (the one ticker allow-list) before it is part
of a view name, and a symbol the app does not hold gets ``not_covered`` and no
per-symbol view is read. The document is built from the CLEANED symbol only.

This module never imports ``main``, and loads the board's page modules on
first use, as ``main`` does for every page.

Design: docs/plans/2026-12-27-symbol-snapshot-design.md
"""
import datetime as _dt
from urllib.parse import quote
from zoneinfo import ZoneInfo

from fastapi.responses import HTMLResponse, JSONResponse

import bus_client
from pages.options.theme import NEG_HEX, POS_HEX
from shared import symbol_snapshot_config as _cfg
from shared.symbols import clean_symbol, display_symbol

ASSET_BASE = "/static/snapshot"
_CT = ZoneInfo("America/Chicago")

# Seams (and the two bus calls this module makes). ``read_shared`` parses a
# view once per version for the whole process: treat what it returns as
# read-only, as ``snapshot_facts.board`` does.
_read = bus_client.read_shared
_versions = bus_client.read_versions


def _not_covered(sym, ver=""):
    return {"state": "not_covered", "symbol": sym or "",
            "display": display_symbol(sym) if sym else "", "ver": ver}


def payload(raw_symbol, ver, *, public) -> dict:
    """The board's data for one poll. See the module docstring."""
    sym = clean_symbol(raw_symbol)
    if sym is None:
        return _not_covered(None)
    from pages import snapshot_doc, snapshot_facts, snapshot_svg
    views = snapshot_facts.views(sym, public=public)
    found = _versions(views)
    now_ver = ".".join("-" if found.get(v) is None else str(found[v]) for v in views)
    if ver and ver == now_ver:
        return {"ver": now_ver, "unchanged": True}
    matrix = _read(snapshot_facts.MATRIX)
    if not snapshot_facts.held(sym, matrix, _cfg.config()["scope"]["exclude"]):
        return _not_covered(sym, now_ver)
    data = {snapshot_facts.MATRIX: matrix}
    for view in views:
        if view not in data:
            data[view] = _read(view)
    board = snapshot_facts.board(sym, data, public=public, now=_dt.datetime.now(_CT))
    if board.get("state") != "ok":
        return dict(board, ver=now_ver)
    board["svg"] = {
        "stage": snapshot_svg.stage_svg(board["stage"]),
        "left": snapshot_svg.bars_svg(board["left"]),
        "gauge": snapshot_svg.gauge_svg(board["vol"]["rank"]),
        "spheres": snapshot_svg.spheres_svg(board["flow"]["calls"], board["flow"]["puts"]),
    }
    board["html"] = snapshot_doc.fragments(board)
    board["ver"] = now_ver
    return board


def board_url(base, symbol) -> str:
    """The document's address for a CLEANED symbol (``$SPX`` is encoded)."""
    return f"{base}/board?symbol={quote(symbol or '', safe='')}"


def register(app, *, base, public) -> None:
    """Add the document and data routes under ``base`` to ``app``."""

    @app.get(f"{base}/board", include_in_schema=False)
    def _board(symbol: str | None = None) -> HTMLResponse:
        from pages import snapshot_doc
        sym = clean_symbol(symbol) or ""
        return HTMLResponse(snapshot_doc.document(
            data_url=f"{base}/board/data?symbol={quote(sym, safe='')}",
            asset_base=ASSET_BASE,
            poll_sec=_cfg.config()["board"]["poll_sec"],
            pos_hex=POS_HEX, neg_hex=NEG_HEX))

    @app.get(f"{base}/board/data", include_in_schema=False)
    def _data(symbol: str | None = None, ver: str | None = None) -> JSONResponse:
        return JSONResponse(payload(symbol, ver, public=public),
                            headers={"Cache-Control": "no-store"})
