"""The Symbol board's gamma terrain: net dealer gamma by strike and expiration.

The board's stage draws a terrain whose width is price, whose depth is days to
expiration and whose height is net gamma exposure. The 15-minute scan already
fetches every scan symbol's chains out to 45 days, so the terrain is built from
those chains and costs no Schwab call of its own.

``collect`` is the scan's ``on_chains`` hook: it cuts one symbol's chains to a
small grid and keeps it. ``take`` hands the kept grids to the handler, which
publishes one view per symbol (``cache:options:gamma_terrain:<SYMBOL>``).

The grid is net gamma summed into equal price bins across ``spot`` plus or
minus ``band_pct``, one row per expiration. It is the raw sums: the page
smooths them when it draws. A symbol with fewer than two expirations holding
any gamma gets no terrain, and the page draws its flat stage.

Imports nothing from ``compute``. Settings: ``config/symbol_snapshot.toml
[terrain]``. Design: docs/plans/2027-01-01-gamma-terrain-design.md
"""
import datetime as _dt
import threading

from services import _degrade
from shared import symbol_snapshot_config as _cfg
from shared.numeric import finite

KEY_PREFIX = "cache:options:gamma_terrain"
_EVERY = 10_000                  # "every expiration" as compute_term_grid's top_n
_MIN_ROWS = 2                    # one expiration is a ridge, not a terrain
_LOCK = threading.Lock()
_KEPT: dict = {}


def key(symbol) -> str:
    return f"{KEY_PREFIX}:{symbol}"


def build(engine, symbol, chains, spot, *, today, conf) -> dict | None:
    """The terrain for one symbol, or ``None`` when there is none to draw.

    ``chains`` is any number of chain dicts (the scan's windows); an expiration
    listed in two of them is summed once per chain, and the scan's windows do
    not overlap. ``today`` is the date the days to expiration count from."""
    spot = finite(spot)
    if spot is None or spot <= 0:
        return None
    bins = conf["bins"]
    band = conf["band_pct"] / 100.0
    lo, hi = spot * (1.0 - band), spot * (1.0 + band)
    step = (hi - lo) / bins
    rows: dict = {}
    for chain in chains:
        if not isinstance(chain, dict):
            continue
        cells = engine.compute_term_grid(chain, top_n=_EVERY).get("cells") or {}
        for exp, strikes in cells.items():
            try:
                dte = (_dt.date.fromisoformat(str(exp)) - today).days
            except ValueError:
                continue
            if not 0 <= dte <= conf["max_dte"] or not isinstance(strikes, dict):
                continue
            row = rows.setdefault(str(exp), {"dte": dte, "net": [0.0] * bins})
            for strike, cell in strikes.items():
                k = finite(strike)
                v = finite(cell.get("net_gex_usd")) if isinstance(cell, dict) else None
                if k is None or v is None or not lo <= k < hi:
                    continue
                # A strike on a bin's edge belongs to the bin it opens, whatever
                # the last bit of the division says.
                row["net"][min(bins - 1, int((k - lo) / step + 1e-9))] += v
    kept = [{"exp": exp, "dte": row["dte"], "net": [round(v) for v in row["net"]]}
            for exp, row in sorted(rows.items()) if any(row["net"])]
    if len(kept) < _MIN_ROWS:
        return None
    return {"symbol": symbol, "date": today.isoformat(), "spot": round(spot, 4),
            "lo": round(lo, 4), "hi": round(hi, 4), "rows": kept}


def collect(symbol, chains, spot, *, engine=None, today=None) -> None:
    """The scan's ``on_chains`` hook: build and keep one symbol's terrain.
    Never raises: a terrain is a picture, and the scan must not fail for it."""
    try:
        conf = _cfg.config()["terrain"]
        if not conf["enabled"]:
            return
        if engine is None:
            import gamma_tool
            engine = gamma_tool.GammaEngine()
        windows = chains.values() if isinstance(chains, dict) else ()
        built = build(engine, symbol, windows, spot,
                      today=today or _dt.date.today(), conf=conf)
    except Exception:
        _degrade.degraded("options.gamma_terrain", detail=str(symbol))
        return
    if built is not None:
        with _LOCK:
            _KEPT[symbol] = built


def take() -> dict:
    """Every terrain kept since the last call, by symbol. Empties the store."""
    with _LOCK:
        kept = dict(_KEPT)
        _KEPT.clear()
    return kept


def publish(bus, terrains, now_ts) -> int:
    """Write one view per symbol, kept for ``keep_hours``. Returns the count."""
    ttl = _cfg.config()["terrain"]["keep_hours"] * 3600
    for symbol, terrain in terrains.items():
        bus.cache_set(key(symbol), {**terrain, "ts": now_ts}, ttl=ttl)
    return len(terrains)
