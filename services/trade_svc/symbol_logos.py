"""Company logos for the Symbol Snapshot's tiles and boards.

``services/pictures/logos.logo`` already finds a company's logo (Wikidata, the
same ticker on a US exchange, a public domain file) and keeps its answer on
disk. Tier 1 may not import that package, and the public process may not read
another service's folder, so this module shrinks each found logo and puts it
on the bus: one ``cache:trade:symbol_logo:<SYM>`` per logo, and
``cache:trade:symbol_logos``, the list of symbols that have one. A symbol not
on the list shows its ticker's letters.

A file the owner supplied, ``logo_files/<SYM>.png``, comes first.

A company with no usable file there has its own icon named in ``[logos] sites``
(the owner's choice, 2026-12-30). That one is fetched here and never through
the pictures package, whose cards take public domain files only. A fetch that
fails keeps the logo already on the bus.

Stocks only: a fund or an index has no company logo to find. Neither view
carries a time, so an unchanged logo bumps no version.
"""
import base64
import io
import logging
import pathlib
import time

import requests
from urllib3.exceptions import HTTPError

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


FILES = pathlib.Path(__file__).with_name("logo_files")
_AGENT = {"User-Agent": "Mozilla/5.0 (compatible; stock-card-logos/1.0)"}
_SITE_TIMEOUT_SEC = 12
_SITE_MAX_BYTES = 1_000_000


def _get(url):
    """The bytes at ``url``, or None (a seam: it reads the network)."""
    with requests.get(url, headers=_AGENT, timeout=_SITE_TIMEOUT_SEC,
                      stream=True) as r:
        r.raise_for_status()
        body = r.raw.read(_SITE_MAX_BYTES + 1, decode_content=True)
    return body if len(body) <= _SITE_MAX_BYTES else None


def _supplied(symbol):
    """The bytes of the owner's own file for ``symbol``, or None. The name is
    matched against the folder's listing, so a symbol never becomes a path."""
    found = {p.stem: p for p in FILES.glob("*.png")}.get(symbol)
    return found.read_bytes() if found else None


def _site_logo(bus, symbol, url, px):
    """The company's own icon, shrunk; the one already on the bus when it
    cannot be fetched now; else None."""
    try:
        small = shrink(_get(url), px)
    except (requests.RequestException, HTTPError, OSError) as exc:
        logger.info("icon for %s could not be fetched (%s)", symbol, type(exc).__name__)
        small = None
    if small:
        return small
    kept = bus.cache_get(key(symbol))
    text = kept.payload.get("png") if kept and isinstance(kept.payload, dict) else None
    return base64.b64decode(text) if isinstance(text, str) else None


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
        site = logos_cfg["sites"].get(symbol)
        local = False
        began = _monotonic()
        try:
            small = shrink(_supplied(symbol), logos_cfg["px"])
            local = small is not None
            if not local:
                small = (_site_logo(bus, symbol, site, logos_cfg["px"]) if site
                         else shrink(_find(symbol), logos_cfg["px"]))
        except Exception:  # noqa: BLE001 - one company's logo, never the run
            _degrade.degraded("trade.symbol_logo", detail=symbol)
            continue
        if not (site or local) and logos_cfg["pause_sec"] and _monotonic() - began > _FETCHED_AFTER_SEC:
            sleep(logos_cfg["pause_sec"])
        if small:
            bus.cache_set(key(symbol),
                          {"png": base64.b64encode(small).decode("ascii")},
                          skip_unchanged=True)
            have.append(symbol)
    bus.cache_set(LIST_KEY, {"symbols": have}, skip_unchanged=True)
    return len(have)
