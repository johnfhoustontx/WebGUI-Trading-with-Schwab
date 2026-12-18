"""What Dealer Positioning does differently for /ES and /NQ.

A sibling of ``gamma`` so the page's size ceilings only fall. Pure: it reads the
snapshot the service published and returns words; the page decides where they go.

A future's snapshot carries ``futures_session`` (the Globex session shown) and
``banded_pct`` (how far from the price its strikes are kept). While the future
is not trading (the 16:00-17:00 CT halt, a weekend, a holiday) the proxy refuses
its chain, so ``options_svc`` publishes the last snapshot that built, unchanged
(``handlers.futures_last_good_key``), and ``futures_session`` names that
snapshot's session. After a Redis flush there is none to publish, and the page is
blank until the future next trades. It has no flow, no premium ladder and no term
grid, so the panels built from those say so instead of drawing zeros.
"""
import datetime as _dt

from shared import market_calendar as _mc
from shared import symbols as _symbols

from pages import fmt as _fmt

# The panels with nothing behind them for a future: view name -> what is missing.
_MISSING = {
    "Flow": "traded premium",
    "Open Interest": "the expiry term grid",
    "Term": "the expiry term grid",
}


def is_future(snap_or_symbol) -> bool:
    """True when the snapshot (or the bare symbol) is one of the gamma futures."""
    sym = snap_or_symbol.get("symbol") if isinstance(snap_or_symbol, dict) \
        else snap_or_symbol
    return str(sym or "").strip().upper() in _symbols.futures_gamma_symbols()


def hides_view(snap, view) -> bool:
    """A view a future has no data for."""
    return is_future(snap) and view in _MISSING


def unavailable_text(snap, view) -> str:
    sym = (snap or {}).get("symbol") or "This future"
    return (f"Futures options carry no {_MISSING.get(view, 'data')} here "
            f"({sym}), so this panel is not drawn.")


def band_note(snap, now=None) -> str:
    """The line under the controls for a future; empty for anything else.

    The band comes from the payload (``banded_pct``). A session other than
    today's is named, because on a weekend or a holiday the page shows the last
    session that has rows."""
    if not is_future(snap):
        return ""
    pct = snap.get("banded_pct")
    if isinstance(pct, (int, float)) and not isinstance(pct, bool):
        text = f"Futures options, strikes within {_fmt.plain(pct)}% of the price"
    else:
        text = "Futures options, strikes near the price"
    shown = snap.get("futures_session")
    # The session in force now, not the calendar date: at 18:00 CT it is
    # tomorrow's, and showing tonight's session is not worth a remark.
    current = _mc.futures_session_date(now or _dt.datetime.now(_mc.CT))
    if shown and str(shown) != current.isoformat():
        text += f" · session of {shown}"
    return text


def paint_note(label, snap, view) -> None:
    """Put the band note on ``label``; hidden when there is none (an equity, no
    snapshot, or the Net Prem view, which belongs to no one symbol)."""
    label.text = band_note(snap) if view != "Net Prem" else ""
    label.set_visibility(bool(label.text))
