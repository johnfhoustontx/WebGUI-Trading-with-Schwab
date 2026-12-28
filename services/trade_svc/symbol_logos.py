"""Company logos for the Symbol Snapshot's tiles and boards.

``services/pictures/logos.logo`` already finds a company's logo (Wikidata, the
same ticker on a US exchange, a public domain file) and keeps its answer on
disk. Tier 1 may not import that package, and the public process may not read
another service's folder, so this module shrinks each found logo and puts it
on the bus: one ``cache:trade:symbol_logo:<SYM>`` per logo, and
``cache:trade:symbol_logos``, the list of symbols that have one. A symbol not
on the list shows its ticker's letters.

Stocks only: a fund or an index has no company logo to find. Neither view
carries a time, so an unchanged logo bumps no version.
"""
import base64
import io
import logging
import time

from services import _degrade
from services.trade_svc import symbol_profile_store as store
from shared import symbol_snapshot_config as cfg

logger = logging.getLogger(__name__)

VIEW = "trade:symbol_logo"
LIST_KEY = "cache:trade:symbol_logos"
# A lookup answered from the disk returns at once; one slower than this went
# to the network, and Wikimedia refuses lookups that follow each other closely.
_FETCHED_AFTER_SEC = 0.5
_monotonic = time.monotonic


def key(symbol) -> str:
    return f"cache:{VIEW}:{symbol}"


def _find(symbol):
    """PNG bytes or None (a seam: the lookup reads the network and the disk)."""
    from services.pictures import logos
    return logos.logo(symbol)


def shrink(png, px):
    """``png`` fitted inside ``px`` by ``px``, never enlarged; None when it is
    not a picture."""
    if not png:
        return None
    from PIL import Image
    try:
        with Image.open(io.BytesIO(png)) as im:
            im = im.convert("RGBA")
            im.thumbnail((px, px))
            out = io.BytesIO()
            im.save(out, format="PNG", optimize=True)
            return out.getvalue()
    except (OSError, ValueError):
        return None


def refresh(bus, conn, symbols, *, sleep=time.sleep) -> int:
    """Publish every held stock's logo and the list of those that have one.
    Returns how many have one. A lookup that went to the network is followed
    by ``[logos] pause_sec``."""
    logos_cfg = cfg.config()["logos"]
    have = []
    for symbol in symbols if logos_cfg["enabled"] else ():
        kind = ((store.get(conn, symbol) or {}).get("profile") or {}).get("kind")
        if kind != "stock":
            continue
        began = _monotonic()
        try:
            small = shrink(_find(symbol), logos_cfg["px"])
        except Exception:  # noqa: BLE001 - one company's logo, never the run
            _degrade.degraded("trade.symbol_logo", detail=symbol)
            continue
        if logos_cfg["pause_sec"] and _monotonic() - began > _FETCHED_AFTER_SEC:
            sleep(logos_cfg["pause_sec"])
        if small:
            bus.cache_set(key(symbol),
                          {"png": base64.b64encode(small).decode("ascii")},
                          skip_unchanged=True)
            have.append(symbol)
    bus.cache_set(LIST_KEY, {"symbols": have}, skip_unchanged=True)
    return len(have)
