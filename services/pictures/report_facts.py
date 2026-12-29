"""What a market report says, read off the report's own page.

The report picture (``report_scene.py``) prints these figures, so none of them
passes through Claude: each comes from the element the report itself marks it
with. Two formats exist, and both give the same dict: the six-page report (its
``hn`` tiles, ``dk`` readings, ``ns-call`` rows) and the weekly review (``kpi``
tiles, ``conf`` calls, ``brow`` sector bars). A part a report does not have is
empty, never guessed. PURE.
"""
import re
from html.parser import HTMLParser

_VOID = {"br", "hr", "img", "input", "link", "meta", "col", "wbr", "source"}
_SKIP = {"script", "style"}
_NUM = r"\d[\d,]*(?:\.\d+)?"
_CHANGE = re.compile(rf"([+\-−])\s*({_NUM})\s*(%|points?)?")
_DATE = re.compile(r"\b(Mon|Tue|Wed|Thu|Fri|Sat|Sun) (\d{1,2}) ([A-Z][a-z]{2}) (\d{4})\b")
_AS_OF = re.compile(r"\b\d{1,2}:\d{2} CT\b")


class _Node:
    def __init__(self, tag="", attrs=(), up=None):
        self.tag, self.up, self.kids = tag, up, []
        self.attrs = {k: v or "" for k, v in attrs}
        self.classes = set(self.attrs.get("class", "").split())

    def walk(self):
        for k in self.kids:
            if isinstance(k, _Node):
                yield k
                yield from k.walk()

    def all(self, cls=None, tag=None):
        return [n for n in self.walk() if (cls is None or cls in n.classes) and (tag is None or n.tag == tag)]

    def first(self, cls=None, tag=None):
        return next(iter(self.all(cls, tag)), None)

    def text(self):
        out = []

        def go(n):
            for k in n.kids:
                if isinstance(k, str):
                    out.append(k)
                elif k.tag not in _SKIP:
                    out.append(" ")
                    go(k)
                    out.append(" ")
        go(self)
        return re.sub(r"\s+([.,;:%])", r"\1", " ".join("".join(out).split()))


class _Tree(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = self.at = _Node()

    def handle_starttag(self, tag, attrs):
        n = _Node(tag, attrs, self.at)
        self.at.kids.append(n)
        if tag not in _VOID:
            self.at = n

    def handle_startendtag(self, tag, attrs):
        self.at.kids.append(_Node(tag, attrs, self.at))

    def handle_endtag(self, tag):
        n = self.at
        while n is not None and n.tag != tag:
            n = n.up
        if n is not None and n.up is not None:
            self.at = n.up

    def handle_data(self, data):
        self.at.kids.append(data)


def _text(node):
    return node.text() if node is not None else ""


def number(value):
    """``"▼ −0.27%"`` -> -0.27, ``"7,475.25"`` -> 7475.25, or None."""
    m = re.search(rf"([+\-−]?)\s*({_NUM})", str(value or ""))
    if not m:
        return None
    v = float(m.group(2).replace(",", ""))
    return -v if m.group(1) in ("-", "−") else v


def change(value):
    """The change alone, as printed: ``"▼ −0.27%"`` -> ``"−0.27%"``."""
    m = _CHANGE.search(str(value or ""))
    if not m:
        return ""
    unit = m.group(3) or ""
    return f"{'+' if m.group(1) == '+' else '−'}{m.group(2)}{'%' if unit == '%' else ' pts' if unit else ''}"


def _tile(name, value, delta, note=""):
    # A tile that is itself a change ("Big Ten average −0.27%, 2 of 10 up").
    name = re.sub(r"^The (?=\w)", "", name)
    name = re.sub(r",? Wall Street.s fear gauge", "", name)
    name = re.sub(r" fund(?= \()|\s*\([^)]*close\)$", "", name[:1].upper() + name[1:])
    if change(value) and number(value) is not None and value.strip()[:1] in "+-−":
        return {"name": name, "value": "", "change": change(value), "note": delta or note}
    return {"name": name, "value": value, "change": change(delta), "note": note}


def _confidence(text):
    m = re.search(r"(\d{1,3})\s*%", text or "")
    return int(m.group(1)) if m else None


def _desk(pairs):
    """``pairs``: (label, value, note). The four readings a picture may show."""
    out = {}
    for label, value, note in pairs:
        key = label.strip().lower()
        if key == "sentiment" and "sentiment" not in out:
            n, avg = number(value), re.search(rf"average ({_NUM})", note)
            if n is not None and 0 <= n <= 10:
                out["sentiment"] = {"value": n, "shown": value.split("/")[0].strip(),
                                    "word": note.split(".")[0].strip(), "average": avg.group(1) if avg else ""}
        elif key == "momentum" and value:
            out["momentum"] = value
        elif key == "regime" and value:
            conf = re.search(rf"({_NUM})% model confidence", note)
            out["regime"] = {"word": value, "confidence": conf.group(1) if conf else ""}
    return out


def _six_page(r):
    out = {"tiles": [_tile(_text(n.first("lab")), _text(n.first("hv")), _text(n.first("hc"))) for n in r.all("hn")]}
    out["desk"] = _desk([(_text(n.first("lab")), _text(n.first("dkv")), _text(n.first("dkn"))) for n in r.all("dk")])
    out["calls"] = [{"text": _text(n.first("cn")), "confidence": _confidence(n.attrs.get("data-confidence", "") + "%")}
                    for n in r.all("ns-call")]
    thesis = _text(r.first("ns-thesis"))
    m = re.search(r"\s*Confidence:?\s*(\d{1,3})%\.?", thesis)
    out["thesis"] = {"text": thesis[:m.start()].strip() if m else thesis,
                     "confidence": int(m.group(1)) if m else None}
    out["events"] = []
    for w in r.all("wt"):
        row = w
        while row is not None and row.tag != "tr":
            row = row.up
        cells = [_text(c) for c in row.kids if isinstance(c, _Node)] if row is not None else []
        if len(cells) >= 2:
            out["events"].append({"when": cells[0], "what": cells[1], "weight": w.text()})
    out["risks"] = [n.text() for n in r.all("rt")]
    out["movers"] = []
    for n in r.all("tk"):
        cells = [_text(c) for c in n.up.kids if isinstance(c, _Node)]
        ticker = _text(n.first(tag="b"))
        price = next((c for c in cells if c.startswith("$")), "")
        move = next((change(c) for c in cells[3:] if change(c)), "")
        if ticker and price and move:
            out["movers"].append({"ticker": ticker, "name": n.text()[len(ticker):].strip(), "last": price,
                                  "change": move, "group": cells[1]})
    # "The Big Ten since the open: 10 of 10 higher": the moves are not always the day's.
    when = next((m for m in (re.match(r"The Big Ten ([^:]+):", h.text()) for h in r.all(tag="h3")) if m), None)
    out["movers_when"] = when.group(1).strip().replace("half-day close", "close") if when else ""
    out["sectors"] = [{"name": _text(n.first("bl")), "change": change(_text(n.first("bvv")))} for n in r.all("br")]
    return out


def _weekly(r):
    tiles, grade = [], None
    for n in r.all("kpi"):
        name, value, note = _text(n.first("klab")), _text(n.first("kval")), _text(n.first("knote"))
        if "grade" in name.lower():
            hit = re.search(rf"({_NUM})% of the time", note)
            grade = {"letter": value, "hit": hit.group(1) if hit else ""}
        else:
            tiles.append(_tile(name, value, _text(n.first("kdel"))))
    pairs = []
    for li in r.all(tag="li"):
        m = re.match(r"(Sentiment|Momentum|Market regime): (.*)", li.text())
        if not m:
            continue
        body = m.group(2)
        if m.group(1) == "Sentiment":
            got = re.match(rf"([\w ]+), ({_NUM}) on a scale", body)
            avg = re.search(rf"averaged ({_NUM}) over the last five", body)
            if got:
                pairs.append(("Sentiment", f"{got.group(2)} / 10",
                              got.group(1) + "." + (f" Five-day average {avg.group(1)}." if avg else "")))
        else:
            pairs.append((m.group(1).replace("Market regime", "Regime"), body.split(".")[0], ""))
    calls = [{"text": _text(n.first("ccall")), "confidence": _confidence(_text(n.first("cval")))}
             for n in r.all("conf") if n.first("ccall")]
    events = []
    for table in r.all(tag="table"):
        heads = [h.text() for h in table.all(tag="th")]
        if heads[:3] == ["Day", "Time", "Event"]:
            for tr in table.all(tag="tr"):
                cells = [c.text() for c in tr.all(tag="td")]
                if len(cells) >= 3 and not cells[2].lower().startswith("no major"):
                    events.append({"when": f"{cells[0]}, {cells[1]}", "what": cells[2], "weight": ""})
    sectors = [{"name": _text(n.first(tag="b")), "ticker": _text(n.first(tag="span")),
                "change": change(_text(n.first("bval")))} for n in r.all("brow") if n.first("bval")]
    for s in sectors:                      # the week's chip move is a sector bar here, not a tile
        if s["ticker"] == "SMH" and s["change"]:
            tiles.append({"name": "Chip stocks (SMH)", "value": "", "change": s["change"], "note": "this week"})
    return {"tiles": tiles, "desk": _desk(pairs), "calls": calls, "events": events, "sectors": sectors,
            "risks": [_text(n) for n in r.all("trig")], "movers": [], "movers_when": "", "grade": grade,
            "thesis": {"text": _text(r.first("dek")), "confidence": None}}


def read(document):
    """The report's facts, or None when the page is not a report this can read:
    a picture needs its headline, both big indexes and one call."""
    tree = _Tree()
    tree.feed(str(document or ""))
    r = tree.root
    six = bool(r.first("hn"))
    out = (_six_page if six else _weekly)(r)
    chip, whole = r.first("slotchip"), r.text()
    said = _text(chip)
    day = _DATE.search(said) or _DATE.search(whole)
    as_of = _AS_OF.search(said)
    out.update(kind="six" if six else "weekly", headline=_text(r.first(tag="h1")),
               label=(chip.attrs.get("data-label") if chip is not None else "") or said.split("·")[0].strip(),
               date=" ".join(day.groups()) if day else "", as_of=as_of.group(0) if as_of else "")
    out.setdefault("grade", None)
    out["tiles"] = [t for t in out["tiles"] if t["name"] and (t["value"] or t["change"])]
    if "globex" in out["label"].lower():         # only futures trade on a Sunday evening
        for t in out["tiles"]:
            if "futures" not in t["name"].lower() and not t["note"]:
                t["note"] = "last close"
    out["calls"] = [c for c in out["calls"] if c["text"] and c["confidence"]]
    out["sectors"] = [s for s in out["sectors"] if s["name"] and s["change"]]
    if not (out["headline"] and out["calls"] and index_tile(out, "S&P 500") and index_tile(out, "Nasdaq-100")):
        return None
    return out


def index_tile(facts, name):
    """The tile of an index itself, not of a fund that weights it another way."""
    return next((t for t in facts["tiles"] if t["name"].startswith(name) and t["value"]), None)


def tile(facts, part):
    return next((t for t in facts["tiles"] if part.lower() in t["name"].lower()), None)
