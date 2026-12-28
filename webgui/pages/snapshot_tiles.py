"""The Symbol Snapshot's tiles: one row of facts per held symbol.

Pure. ``rows`` joins three views into what a tile shows: the held set and its
order from the options matrix (the one rule,
``shared.symbol_snapshot_config.held_from_matrix``), the name and sector from
``trade:symbol_tiles``, and the price from ``market:held_quotes``, which moves
on the Macro Board's cadence. A symbol whose quote has not arrived still gets a
tile, with the matrix's one-minute price if it has one and ``No reading`` if
not: a missing price is never a zero.

Design: docs/plans/2026-12-27-symbol-snapshot-design.md
"""
from pages import fmt
from pages.fmt import num as _num
from shared import symbol_snapshot_config as _cfg
from shared.symbols import display_symbol

NO_READING = "No reading"
# What stands where a sector would, for a symbol that has none.
_KIND_WORD = {"fund": "Fund", "index": "Index", "future": "Future"}


def _by_symbol(tiles_view):
    rows = tiles_view.get("symbols") if isinstance(tiles_view, dict) else None
    return {r.get("symbol"): r for r in rows if isinstance(r, dict)} \
        if isinstance(rows, list) else {}


def _matrix_rows(matrix):
    rows = matrix.get("rows") if isinstance(matrix, dict) else None
    out = {}
    for r in rows if isinstance(rows, list) else []:
        if isinstance(r, dict):
            out.setdefault(r.get("symbol"), r)
    return out


def _kind(symbol, profile):
    """The stored kind, else what the symbol's own name says (``$SPX`` is an
    index, ``/ES`` a future), else ``None``: nothing says what it is yet."""
    return profile.get("kind") or _cfg.kind_by_name(symbol)


_VERDICTS = ("bull", "bear")     # what a tile marks; Mixed marks nothing
# The extended session's name, by the key ``market:held_quotes`` carries.
_EXT_WORD = {"pre": "Pre-market", "post": "Post-market"}


def ext_move(quote):
    """``(text, tone)`` for a quote's pre-market or post-market move, as
    ``Pre-market -1.54%``; ``("", "flat")`` when it carries none. One wording
    for the tiles and the board."""
    ext = quote.get("ext") if isinstance(quote, dict) else None
    ext = ext if isinstance(ext, dict) else {}
    word, pct = _EXT_WORD.get(ext.get("session")), _num(ext.get("pct"))
    if word is None or pct is None:
        return "", "flat"
    return (f"{word} {fmt.pct(pct, signed=True)}",
            "flat" if not pct else ("pos" if pct > 0 else "neg"))


def _with_logo(logos) -> frozenset:
    listed = logos.get("symbols") if isinstance(logos, dict) else None
    return frozenset(s for s in listed if isinstance(s, str)) \
        if isinstance(listed, list) else frozenset()


def rows(tiles_view, quotes_view, matrix, exclude, kinds=None, logos=None) -> list:
    """``[{"symbol", "display", "name", "sector", "price", "change_pct",
    "tone", "ext", "ext_tone", "verdict", "logo"}]`` in held order. ``ext``
    is the pre-market or post-market move in words, ``""`` with none. ``verdict`` is ``"bull"``,
    ``"bear"`` or ``""``; ``logo`` says the symbol is on ``logos``
    (``trade:symbol_logos``), so a tile asks for no picture that is not there. ``kinds`` (``[tiles] kinds``) keeps only those
    kinds of symbol; a symbol whose kind is not known yet is left out, because
    nothing says it is one of them. ``None`` keeps every held symbol."""
    wanted = None if kinds is None else set(kinds)
    held = _cfg.held_from_matrix(matrix if isinstance(matrix, dict) else None,
                                 exclude or [])
    profiles, live = _by_symbol(tiles_view), _matrix_rows(matrix)
    quotes = quotes_view.get("quotes") if isinstance(quotes_view, dict) else None
    quotes = quotes if isinstance(quotes, dict) else {}
    pictured = _with_logo(logos)
    out = []
    for symbol in held:
        profile = profiles.get(symbol) or {}
        if wanted is not None and _kind(symbol, profile) not in wanted:
            continue
        quote = quotes.get(symbol) if isinstance(quotes.get(symbol), dict) else {}
        last, pct = _num(quote.get("last")), _num(quote.get("change_pct"))
        ext, ext_tone = ext_move(quote)
        if last is None:                  # the matrix's one-minute read
            row = live.get(symbol) or {}
            last, pct = _num(row.get("spot")), _num(row.get("day_pct"))
        out.append({
            "symbol": symbol, "display": display_symbol(symbol),
            "name": profile.get("name") or "",
            "sector": profile.get("sector") or _KIND_WORD.get(profile.get("kind"), ""),
            "price": NO_READING if last is None else f"${fmt.price(last)}",
            "change_pct": "" if last is None or pct is None else fmt.pct(pct, signed=True),
            "tone": "flat" if last is None or not pct else ("pos" if pct > 0 else "neg"),
            "ext": ext, "ext_tone": ext_tone,
            "verdict": profile.get("verdict") if profile.get("verdict") in _VERDICTS else "",
            "logo": symbol in pictured,
        })
    return out
