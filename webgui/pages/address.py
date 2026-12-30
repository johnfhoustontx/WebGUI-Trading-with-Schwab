"""The symbol a page was opened on, read from its own address.

On the website the Symbol board's links carry the ticker as ``?symbol=``,
because the app's one-shot stash (``options/handoff.py``) is one value for the
whole process: one reader there, every visitor here. Kept apart from that module
so a public page can read its address without importing the owner's hand-offs."""
from urllib.parse import quote

from nicegui import context

from shared.symbols import clean_symbol


def address_symbol():
    """The ``?symbol=`` of the page being built, through the shared allow-list,
    or ``None``. A string anyone can type; nothing uses it uncleaned."""
    try:
        raw = context.client.request.query_params.get("symbol")
    except Exception:  # noqa: BLE001 - no request (a test, a capture) = no symbol
        return None
    return clean_symbol(raw)


def with_symbol(route, symbol):
    """``route`` with the symbol in its address (``$SPX`` is encoded)."""
    return f"{route}?symbol={quote(str(symbol), safe='')}"
