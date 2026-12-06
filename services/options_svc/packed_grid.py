"""A per-strike gamma grid kept packed in memory (audit EF-01).

``compute._HIST_MEMO`` keeps every one-minute grid of a session for the symbols
the Gamma snapshot rebuilds each minute. Decoded, a grid is a dict of dicts,
``{strike: {"call", "put", "net"}}``: about 300 bytes a strike, so $SPX, SPY and
QQQ held about 564 MB by the close. ``PackedGrid`` keeps the same numbers as four
doubles a strike (about 32 bytes) and reads as a read-only mapping, so every
reader that walks a grid (``items``, ``get``, ``in``, ``len``) gets exactly what
the dict gave it. Doubles, not float32, so a value read back is the value put in.

A cell is built when it is read and is a fresh dict each time: a reader may keep
or change it without touching the memo. ``crop`` builds only the kept strikes,
which is what the snapshot does with every row every minute.

``pack`` is SHAPE-GATED like ``gex_history_db._pack_columnar``: a grid that is
not float strikes in ascending order, each with exactly three floats, is
returned as it is. Imports nothing from ``compute``.
"""
from array import array
from bisect import bisect_left
from collections.abc import Mapping

_FIELDS = ("call", "put", "net")


class PackedGrid(Mapping):
    """``{strike: {"call", "put", "net"}}``, held as two arrays of doubles."""

    __slots__ = ("_k", "_v")

    def __init__(self, strikes, values):
        self._k = strikes          # array('d'), ascending
        self._v = values           # array('d'), call, put, net per strike

    def _at(self, i):
        v, j = self._v, 3 * i
        return {"call": v[j], "put": v[j + 1], "net": v[j + 2]}

    def _index(self, key):
        try:
            i = bisect_left(self._k, key)
        except TypeError:
            return -1
        if i < len(self._k) and self._k[i] == key:
            return i
        return -1

    def __getitem__(self, key):
        i = self._index(key)
        if i < 0:
            raise KeyError(key)
        return self._at(i)

    def __contains__(self, key):
        return self._index(key) >= 0

    def __iter__(self):
        return iter(self._k)

    def __len__(self):
        return len(self._k)

    def items(self):
        return [(k, self._at(i)) for i, k in enumerate(self._k)]

    def to_dict(self):
        """The grid as the plain dict it was packed from."""
        return dict(self.items())

    def crop(self, keep):
        """``{k: v for k, v in grid.items() if k in keep}``, building only the
        kept cells."""
        return {k: self._at(i) for i, k in enumerate(self._k) if k in keep}


def pack(grid):
    """``grid`` packed, or ``grid`` itself when this layout cannot hold it."""
    if grid.__class__ is not dict or not grid:
        return grid
    strikes, values = array("d"), array("d")
    prev = None
    for key, cell in grid.items():
        if key.__class__ is not float or (prev is not None and not key > prev):
            return grid
        if cell.__class__ is not dict or len(cell) != 3:
            return grid
        for field in _FIELDS:
            value = cell.get(field)
            if value.__class__ is not float:
                return grid
            values.append(value)
        strikes.append(key)
        prev = key
    return PackedGrid(strikes, values)


def plain(grid):
    """A packed grid as a plain dict; anything else as it is."""
    return grid.to_dict() if isinstance(grid, PackedGrid) else grid


# What a history row's grid may be: what the readers test with isinstance.
GRID_TYPES = (dict, PackedGrid)


def crop(grid, keep):
    """``grid`` restricted to the strikes in ``keep``, as a plain dict.

    ``keep=None`` means no crop: a packed grid comes back as its plain dict and
    anything else as it is. An empty grid, or one that is not a grid, passes
    through unchanged."""
    if isinstance(grid, PackedGrid):
        return grid.to_dict() if keep is None else grid.crop(keep)
    if keep is None or not isinstance(grid, dict) or not grid:
        return grid
    return {k: v for k, v in grid.items() if k in keep}


def pack_rows(rows):
    """History rows ``(ts, spot, flip, top_pos, top_neg, net_total, grid)`` with
    each grid packed, unless ``config/services.toml [gamma_history] pack`` is off."""
    from shared import service_limits
    if not service_limits.gamma_history_pack():
        return rows
    return [tuple(r[:6]) + (pack(r[6]),) + tuple(r[7:])
            if isinstance(r, (list, tuple)) and len(r) > 6 else r for r in rows]
