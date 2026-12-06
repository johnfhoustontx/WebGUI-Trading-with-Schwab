"""One Dealer Positioning heatmap per process, not one per tab (audit IO-02 / EF-05).

Every open Dealer Positioning tab, on the app and the public site, rebuilt the
same heatmap on the event loop each minute: 32 ms a tab (231 ms with contours),
so ten visitors held the loop for up to a second a minute for everyone on the
origin. The rows a tab draws are the list ``bus_client.read_shared`` hands every
tab at one version, so the SAME list object means the same rows, exactly.

``rows`` re-floats a shared list once and hands every tab the same result;
``figure`` builds the heatmap once per (that list, every other argument) and
hands every tab the same figure. Both are READ-ONLY to the caller, like
``read_shared``'s payload: a tab that edits one changes what every tab draws.

An entry holds its source list, so a list's id cannot be reused while it is
kept; at most ``KEEP`` entries are kept, newest last. Event-loop only (no lock):
every caller is a page timer or handler.
"""
from collections import OrderedDict

KEEP = 16

_ROWS: "OrderedDict[int, tuple]" = OrderedDict()
_FIGS: "OrderedDict[tuple, tuple]" = OrderedDict()


def reset():
    """Drop everything kept (tests)."""
    _ROWS.clear()
    _FIGS.clear()


def _put(store, key, value):
    store[key] = value
    store.move_to_end(key)
    while len(store) > KEEP:
        store.popitem(last=False)


def rows(raw, refloat):
    """``refloat(raw)``, computed once per ``raw`` list object."""
    if not isinstance(raw, list) or not raw:
        return refloat(raw)
    hit = _ROWS.get(id(raw))
    if hit is not None and hit[0] is raw:
        _ROWS.move_to_end(id(raw))
        return hit[1]
    out = refloat(raw)
    _put(_ROWS, id(raw), (raw, out))
    return out


def figure(build, raw, rows_, view, legend, renew=None, **kw):
    """``build(rows_, view, legend=legend, **kw)``, once per ``raw`` and arguments.

    ``raw`` is the shared history list ``rows_`` was made from; ``legend`` is the
    builder's output dict and is filled on a hit as on a build. ``renew(fig)``
    is applied to a kept figure before it is handed out again: the heatmap's
    contour series need a number that is new on every paint (``gamma.
    renew_contour_builds``), and a kept figure would repeat the last one. An
    argument that cannot be turned into a key builds without keeping anything."""
    try:
        key = (id(raw), view, repr(sorted(kw.items())))
    except Exception:  # noqa: BLE001 - an unkeyable argument: just build
        return build(rows_, view, legend=legend, **kw)
    hit = _FIGS.get(key)
    if hit is not None and hit[0] is raw:
        _FIGS.move_to_end(key)
        legend.update(hit[2])
        return renew(hit[1]) if renew is not None else hit[1]
    fig = build(rows_, view, legend=legend, **kw)
    if isinstance(raw, list) and raw:
        _put(_FIGS, key, (raw, fig, dict(legend)))
    return fig
