"""The Symbol Snapshot board's routes, for either origin.

``register(app, base=..., public=...)`` adds three GET routes under ``base``
(``/symbol`` on the app, ``/ticker`` on the website):

* ``{base}/board?symbol=``: the board's document (``pages/snapshot_doc.py``);
* ``{base}/logo?symbol=``: the company's logo, a PNG trade_svc put on the bus
  (404 for a symbol with none: the page shows the ticker's letters);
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
import base64
import binascii
import datetime as _dt
from urllib.parse import quote
from zoneinfo import ZoneInfo

from fastapi.responses import HTMLResponse, JSONResponse, Response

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


# Built boards by (symbol, version, origin): every viewer of one board polls
# at the same version, so the second asker gets the first one's work. Small and
# bounded; an entry is never changed once stored.
BUILT_KEEP = 64
_built: dict = {}


def _state(state, sym, ver=""):
    return {"state": state, "symbol": sym or "",
            "display": display_symbol(sym) if sym else "", "ver": ver}


def _version(views, snapshot_facts) -> str:
    """One string that moves when a view does, OR when the dealer collector's
    age crosses its threshold: the stage's state is read off the clock, so the
    versions alone would leave an open board showing old walls as live."""
    found = _versions(views)
    fresh = snapshot_facts._symbol.gex_freshness(_read(snapshot_facts.GEX_STATUS))
    return ".".join(["-" if found.get(v) is None else str(found[v]) for v in views]
                    + [str(fresh)])


def payload(raw_symbol, ver, *, public) -> dict:
    """The board's data for one poll. See the module docstring."""
    sym = clean_symbol(raw_symbol)
    if sym is None:
        return _state("not_covered", None)
    from pages import snapshot_doc, snapshot_facts, snapshot_svg
    matrix = _read(snapshot_facts.MATRIX)
    cold = not isinstance(matrix, dict)
    if not cold and not snapshot_facts.held(sym, matrix,
                                           _cfg.config()["scope"]["exclude"]):
        # Before any per-symbol key is probed: a stranger's ticker names none.
        now_ver = _version((snapshot_facts.MATRIX,), snapshot_facts)
        if ver and ver == now_ver:
            return {"ver": now_ver, "unchanged": True}
        return _state("not_covered", sym, now_ver)
    views = snapshot_facts.views(sym, public=public)
    now_ver = _version(views, snapshot_facts)
    if ver and ver == now_ver:
        return {"ver": now_ver, "unchanged": True}
    if cold:
        return _state("cold", sym, now_ver)
    key = (sym, now_ver, bool(public))
    if key in _built:
        return dict(_built[key])     # the caller's own top level
    data = {snapshot_facts.MATRIX: matrix}
    for view in views:
        if view not in data:
            data[view] = _read(view)
    board = snapshot_facts.board(sym, data, public=public, now=_dt.datetime.now(_CT))
    if board.get("state") != "ok":
        return dict(board, ver=now_ver)
    # A stage with a terrain goes as a scene the board's script draws and the
    # viewer can turn; the flat stage goes as a finished drawing.
    board["scene"] = snapshot_svg.stage_scene(board["stage"])
    board["svg"] = {
        "stage": "" if board["scene"] else snapshot_svg.stage_svg(board["stage"]),
        "left": snapshot_svg.bars_svg(board["left"]),
        "gauge": snapshot_svg.gauge_svg(board["vol"]["rank"]),
        "spheres": snapshot_svg.spheres_svg(board["flow"]["calls"], board["flow"]["puts"]),
    }
    board["html"] = snapshot_doc.fragments(board)
    board["ver"] = now_ver
    while len(_built) >= BUILT_KEEP:
        _built.pop(next(iter(_built)), None)
    _built[key] = board
    return dict(board)


LOGOS_VIEW = "trade:symbol_logos"
LOGO_VIEW = "trade:symbol_logo"
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
LOGO_MAX_AGE = 3600        # seconds a browser may keep a logo


def logo_url(base, symbol) -> str:
    return f"{base}/logo?symbol={quote(symbol or '', safe='')}"


def logo_png(raw_symbol):
    """The stored logo's bytes, or ``None``. The list of symbols that have a
    logo is the allow-list: a symbol off it names no view of its own."""
    sym = clean_symbol(raw_symbol)
    listed = _read(LOGOS_VIEW)
    listed = listed.get("symbols") if isinstance(listed, dict) else None
    if sym is None or not isinstance(listed, list) or sym not in listed:
        return None
    held = _read(f"{LOGO_VIEW}:{sym}")
    text = held.get("png") if isinstance(held, dict) else None
    try:
        png = base64.b64decode(text, validate=True) if isinstance(text, str) else b""
    except (binascii.Error, ValueError):
        return None
    return png if png.startswith(_PNG_MAGIC) else None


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
            logo_url=logo_url(base, sym),
            asset_base=ASSET_BASE,
            poll_sec=_cfg.config()["board"]["poll_sec"],
            pos_hex=POS_HEX, neg_hex=NEG_HEX))

    @app.get(f"{base}/logo", include_in_schema=False)
    def _logo(symbol: str | None = None) -> Response:
        png = logo_png(symbol)
        if png is None:
            return Response(status_code=404)
        return Response(png, media_type="image/png", headers={
            "Cache-Control": f"max-age={LOGO_MAX_AGE}",
            "X-Content-Type-Options": "nosniff"})

    @app.get(f"{base}/board/data", include_in_schema=False)
    def _data(symbol: str | None = None, ver: str | None = None) -> JSONResponse:
        return JSONResponse(payload(symbol, ver, public=public),
                            headers={"Cache-Control": "no-store"})
