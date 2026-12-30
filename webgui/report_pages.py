"""The Symbol page's two report documents, for either origin.

Deep Dive is served as the HTML the engine wrote; AI Query as a page holding the
prompt and a Copy button. The app serves the owner's last report at
``/symbol/deepdive`` and ``/symbol/deepdive-query`` (``main.py``). The website
serves each SYMBOL's reports at ``{base}/deepdive?symbol=`` and
``{base}/deepdive-query?symbol=`` (:func:`register_public`), because there every
visitor asks for their own.

⚠ ``symbol`` is typed by a stranger on the website: it goes through
``shared.symbols.clean_symbol`` before it is part of a view name. Opening one of
these addresses builds nothing; it only shows what a click already asked for.

This module never imports ``main``.
"""
import html as _h

from fastapi.responses import HTMLResponse

import bus_client
from shared import public_reports as _pr
from shared.symbols import clean_symbol

DEEPDIVE_EMPTY = (
    "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><title>Deep Dive</title></head>"
    "<body style='font-family:system-ui,sans-serif;background:#0c0f15;color:#e9edf3;padding:40px'>"
    "<h3>No Deep Dive generated yet</h3><p>Open Symbol, type a ticker, and click "
    "<b>Deep Dive</b>.</p></body></html>")


def deepdive_html(payload):
    """Standalone deep-dive report HTML from the cached payload (or a placeholder)."""
    html = (payload or {}).get("html")
    return html if isinstance(html, str) and html.strip() else DEEPDIVE_EMPTY


def deepdive_query_html(payload):
    """Wrap the cached chat-prompt markdown in a dark, copyable page (read-only
    textarea + Copy button) so the user can paste it straight into a chat."""
    md = (payload or {}).get("markdown")
    sym = (payload or {}).get("symbol", "")
    if not (isinstance(md, str) and md.strip()):
        return ("<!DOCTYPE html><html><head><meta charset='utf-8'><title>AI Query</title></head>"
                "<body style='font-family:system-ui;background:#0c0f15;color:#e9edf3;padding:40px'>"
                "<h3>No query generated yet</h3><p>Click <b>AI Query</b> on the Symbol page.</p>"
                "</body></html>")
    esc = _h.escape(md)
    return (
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>"
        f"<title>AI Query — {_h.escape(sym)}</title>"
        "<style>body{font-family:system-ui,sans-serif;background:#0c0f15;color:#e9edf3;margin:0;padding:24px}"
        "h3{margin:0 0 12px}button{background:#2563eb;color:#fff;border:0;border-radius:8px;"
        "padding:10px 16px;font-weight:600;cursor:pointer}button:hover{background:#1d4fd1}"
        "textarea{width:100%;height:75vh;margin-top:12px;background:#101a30;color:#e7edf8;"
        "border:1px solid #243353;border-radius:8px;padding:12px;font-family:ui-monospace,monospace;"
        "font-size:12px;box-sizing:border-box}</style></head><body>"
        f"<h3>AI Query — {_h.escape(sym)} "
        "<button onclick=\"navigator.clipboard.writeText(document.getElementById('q').value)."
        "then(()=>{this.textContent='Copied!';setTimeout(()=>this.textContent='Copy',1200)})\">Copy</button></h3>"
        f"<textarea id='q' readonly>{esc}</textarea></body></html>")


def _public(raw_symbol):
    """One symbol's PUBLIC reports, or None. Never the owner's two views."""
    sym = clean_symbol(raw_symbol)
    return None if sym is None else bus_client.read(_pr.result_view(sym))


def register_public(app, *, base) -> None:
    """Add the website's two report routes under ``base`` to ``app``."""
    headers = {"Cache-Control": "no-store", "X-Robots-Tag": "noindex"}

    @app.get(f"{base}/deepdive", include_in_schema=False)
    def _deepdive(symbol: str | None = None) -> HTMLResponse:
        return HTMLResponse(deepdive_html(_public(symbol)), headers=headers)

    @app.get(f"{base}/deepdive-query", include_in_schema=False)
    def _query(symbol: str | None = None) -> HTMLResponse:
        return HTMLResponse(deepdive_query_html(_public(symbol)), headers=headers)
