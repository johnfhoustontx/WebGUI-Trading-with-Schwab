"""A company's logo and plain name for its trade idea card.

The logo comes from Wikimedia Commons, by way of Wikidata: the company is found
by its name (the listed-stocks file) and accepted only when Wikidata itself lists
the SAME ticker for it on a US exchange and that listing has not ended. So a
wrong company's logo cannot appear; at worst there is none, and the card shows
the name alone.

Only a file Commons marks public domain or CC0 is used, because a card has no
room for a credit line. That covers copyright. A logo is still its owner's
trademark; here it names the company the trade is in, and nothing else.

Answers are kept in ``data/logos/`` (``<SYM>.png`` and ``<SYM>.json``): a found
logo for ``[logos] keep_days``, a miss for ``retry_days``. Never raises.
"""
import csv
import functools
import io
import json
import logging
import re
import time

import requests

import repo_paths
from shared import social_cards

log = logging.getLogger(__name__)

WIKIDATA = "https://www.wikidata.org/w/api.php"
COMMONS = "https://commons.wikimedia.org/w/api.php"
AGENT = {"User-Agent": "stock-card-logos/1.0"}
TIMEOUT = 12
BUSY_WAIT = 6
MAX_BYTES = 3_000_000
# NYSE, Nasdaq, NYSE American, NYSE Arca.
_EXCHANGES = {"Q13677", "Q82059", "Q846626", "Q2632892"}
_FREE = re.compile(r"^(public domain|pd\b|cc0)", re.I)
_HOST = re.compile(r"^https://(upload|thumb)\.wikimedia\.org/")
_TAIL = re.compile(r"[,\s]+(inc|incorporated|corp|corporation|company|co|ltd|limited|plc|n\.?v|s\.?a|holdings?|"
                   r"group|trust|the|common stock|class [a-c]|ordinary shares|american depositary shares|"
                   r"platforms|technologies|&)\.?$", re.I)
ETFS = {"SPY": "S&P 500 ETF", "QQQ": "Nasdaq-100 ETF", "IWM": "Russell 2000 ETF", "DIA": "Dow 30 ETF",
        "SMH": "Chip stocks ETF", "XLK": "Technology ETF", "XLF": "Financials ETF", "XLE": "Energy ETF",
        "XLV": "Health care ETF", "XLI": "Industrials ETF", "XLB": "Materials ETF", "XLC": "Communications ETF",
        "XLP": "Staples ETF", "XLRE": "Real estate ETF", "XLU": "Utilities ETF", "XLY": "Consumer ETF",
        "$SPX": "S&P 500", "$NDX": "Nasdaq-100", "$RUT": "Russell 2000", "GLD": "Gold ETF", "TLT": "Treasury bond ETF"}


def _folder():
    return repo_paths.REPO_ROOT / "services" / "options_svc" / "data" / "logos"


@functools.lru_cache(maxsize=1)
def _listed():
    try:
        with open(repo_paths.LISTED_STOCKS_CSV, encoding="utf-8-sig", newline="") as f:
            return {str(r.get("Symbol") or "").upper().strip(): str(r.get("Name") or "").strip()
                    for r in csv.DictReader(f)}
    except (OSError, csv.Error, UnicodeDecodeError):
        return {}


def full_name(symbol):
    """The listed name with the kind of share taken off."""
    name = _listed().get(str(symbol).upper(), "")
    return re.sub(r"\s*(\(The\)|(Class [A-Z] )?(Common|Ordinary|Capital) (Stock|Shares?)|American Depositary.*"
                  r"|New York Registry.*|New$).*", "", name, flags=re.I).strip()


def short_name(symbol):
    """``Comcast Corporation`` -> ``Comcast``; an ETF or index by what it holds."""
    if symbol in ETFS:
        return ETFS[symbol]
    return _plain(full_name(symbol))


def _plain(name):
    name = re.split(r"\s+-\s+|\s*\(", name)[0].strip()
    while True:
        cut = _TAIL.sub("", name).strip(" ,.&")
        if cut == name or not cut:
            return name
        name = cut


def _get(url, **params):
    ask = functools.partial(requests.get, url, params={"format": "json", **params}, headers=AGENT, timeout=TIMEOUT)
    r = ask()
    if r.status_code == 429:            # told to slow down: once more, after a breath
        time.sleep(BUSY_WAIT)
        r = ask()
    r.raise_for_status()
    return r.json()


def _value(snak):
    return ((snak or {}).get("datavalue") or {}).get("value")


def ticker_matches(entity, symbol):
    """True when the entity's own US listing is ``symbol`` today."""
    want = symbol.upper().replace("/", ".").replace("-", ".")
    for claim in (entity.get("claims") or {}).get("P414") or []:
        where = (_value(claim.get("mainsnak")) or {}).get("id")
        q = claim.get("qualifiers") or {}
        names = {str(_value(s) or "").upper().replace("/", ".").replace("-", ".") for s in q.get("P249") or []}
        if where in _EXCHANGES and want in names and not q.get("P582") and claim.get("rank") != "deprecated":
            return True
    return False


def logo_file(entity):
    """The Commons name of the entity's current logo, or None."""
    claims = [c for c in (entity.get("claims") or {}).get("P154") or []
              if c.get("rank") != "deprecated" and not (c.get("qualifiers") or {}).get("P582")]
    claims.sort(key=lambda c: c.get("rank") != "preferred")
    names = [_value(c.get("mainsnak")) for c in claims]
    return next((n for n in names if isinstance(n, str) and n), None)


def _look_up(symbol):
    """``(PNG bytes of a free logo or None, the name people know it by)``. May raise."""
    seen = set()
    for name in dict.fromkeys(n for n in (short_name(symbol), full_name(symbol)) if n):
        found = _get(WIKIDATA, action="wbsearchentities", search=name, language="en", type="item", limit=7)
        ids = [r["id"] for r in found.get("search") or [] if r.get("id") not in seen]
        seen.update(ids)
        if not ids:
            continue
        entities = _get(WIKIDATA, action="wbgetentities", ids="|".join(ids), props="claims|labels", languages="en").get("entities") or {}
        for i in ids:
            entity = entities.get(i) or {}
            file = logo_file(entity) if ticker_matches(entity, symbol) else None
            if file:
                label = ((entity.get("labels") or {}).get("en") or {}).get("value")
                return _download(file), label
    return None, None


def _download(file):
    pages = (_get(COMMONS, action="query", titles=f"File:{file}", prop="imageinfo", iiprop="url|extmetadata",
                  iiurlwidth=500, iiextmetadatafilter="LicenseShortName").get("query") or {}).get("pages") or {}
    info = next(iter((next(iter(pages.values()), {}) or {}).get("imageinfo") or []), {})
    licence = str(((info.get("extmetadata") or {}).get("LicenseShortName") or {}).get("value") or "")
    url = str(info.get("thumburl") or "")
    if not _FREE.match(licence) or not _HOST.match(url):
        log.info("logo %s not used (licence %r)", file, licence[:40])
        return None
    r = requests.get(url, headers=AGENT, timeout=TIMEOUT, stream=True)
    r.raise_for_status()
    raw = r.raw.read(MAX_BYTES + 1, decode_content=True)
    if len(raw) > MAX_BYTES:
        return None
    from PIL import Image
    with Image.open(io.BytesIO(raw)) as im:
        im = im.convert("RGBA")
        im = im.crop(im.getchannel("A").getbbox() or (0, 0, *im.size))
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        return buf.getvalue()


def identity(symbol, *, now=None):
    """``(logo PNG or None, plain name)`` for a card."""
    png = logo(symbol, now=now)
    name = short_name(symbol)
    if symbol not in ETFS:
        try:
            known = json.loads((_folder() / f"{symbol}.json").read_text(encoding="utf-8")).get("name")
            name = _plain(known) if isinstance(known, str) and known else name
        except (OSError, ValueError, AttributeError):
            pass
    return png, name


def logo(symbol, *, now=None):
    """PNG bytes, or None."""
    try:
        cfg = social_cards.config()["logos"]
        if not cfg["enabled"] or not re.fullmatch(r"[A-Z][A-Z.]{0,7}", str(symbol)) or symbol in ETFS:
            return None
        now = time.time() if now is None else now
        png, note = _folder() / f"{symbol}.png", _folder() / f"{symbol}.json"
        try:
            age = (now - float(json.loads(note.read_text(encoding="utf-8"))["at"])) / 86400
        except (OSError, ValueError, KeyError, TypeError):
            age = None
        had = png.read_bytes() if png.is_file() else None
        if age is not None and 0 <= age < cfg["keep_days" if had else "retry_days"]:
            return had
        try:
            got, label = _look_up(symbol)
        except (requests.RequestException, OSError, ValueError) as exc:
            log.info("logo for %s could not be fetched (%s)", symbol, type(exc).__name__)
            return had                  # not remembered: the next idea asks again
        _folder().mkdir(parents=True, exist_ok=True)
        if got:
            png.write_bytes(got)
        note.write_text(json.dumps({"at": now, "found": bool(got), "name": label}), encoding="utf-8")
        return got or had
    except Exception:  # noqa: BLE001 -- a card without a logo is still a card
        log.warning("logo for %s failed", symbol, exc_info=True)
        return None
