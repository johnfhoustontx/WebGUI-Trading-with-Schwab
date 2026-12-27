"""A picture's plan: what the maker sends, and the rules code can check.

``SCHEMA`` is what the maker must return; ``check`` turns it into the plan
``scene.draw`` takes, or says in plain sentences what is wrong. Everything a
picture prints is here as words and numbers, so every number is held to the
source text before anything is drawn. Whether the picture is ABOUT the right
thing is not something code can tell; that is the checker's job (``studio.py``).
"""
import re

from services.pictures import kit, objects
from services.pictures.scene import BARS, PALETTES
from shared.symbols import clean_symbol

PERIODS = ("day", "week", "month", "3 months", "6 months", "year")
MAX_SHAPES = 24
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
_NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")
# Names that carry a number of their own.
_NAMES = re.compile(r"S&P\s?500|Nasdaq[- ]?100|Russell\s?\d{4}|0-?DTE|Dow\s?30|Q[1-4]\b", re.I)
_MINUS = str.maketrans({"-": "−", "–": "−"})


def _obj(props, required=None):
    return {"type": "object", "additionalProperties": False, "properties": props,
            "required": list(required if required is not None else props)}


_T = {"type": "string"}
_PANEL = _obj({
    "kind": {"type": "string", "enum": ["object", "bars", "price", "range"]},
    "title": _T, "note": _T,
    "name": {"type": "string", "description": "object: one of the ready-made objects, or empty when shapes are given"},
    "shapes": {"type": "array", "description": "object: your own drawing, back to front",
               "items": _obj({"d": _T, "fill": _T, "fill2": _T, "stroke": _T, "width": {"type": "number"},
                              "depth": {"type": "number"}}, ["d"])},
    "value": {"type": "string", "description": "object: a short figure printed on it"},
    "bars": {"type": "array", "items": _obj({
        "label": _T, "value": _T,
        "tone": {"type": "string", "enum": list(BARS)}}, ["label", "value"])},
    "symbol": {"type": "string", "description": "price: ticker"},
    "price_name": {"type": "string", "description": "price: the ticker's plain name"},
    "period": {"type": "string", "enum": list(PERIODS)},
    "floor": _T, "ceiling": _T, "now": _T, "now_label": _T,
}, ["kind", "title"])

SCHEMA = _obj({
    "main_point": {"type": "string", "description": "the text's single main point, in one sentence"},
    "palette": {"type": "string", "enum": list(PALETTES)},
    "topic": {"type": "string", "description": "2 to 3 words for the small top line"},
    "subject": {"type": "string", "description": "who or what it is about, unless the headline names it"},
    "headline": _T,
    "hero": _obj({"value": _T, "caption": _T}),
    "verdict": {"type": "string", "description": "the text's own call or bottom line, for the gold pill"},
    "left": _PANEL, "right": _PANEL,
    "tickers_when": _T,
    "tickers": {"type": "array", "items": _obj({"name": _T, "value": _T})},
    "background": _obj({"symbol": _T, "name": _T, "period": {"type": "string", "enum": list(PERIODS)}}),
}, ["main_point", "palette", "topic", "headline", "left", "right", "background"])

def schema(blog):
    """``SCHEMA``; a blog entry is not offered gold, which every one came back in."""
    if not blog:
        return SCHEMA
    colours = {"type": "string", "enum": [p for p in PALETTES if p != "gold"]}
    return {**SCHEMA, "properties": {**SCHEMA["properties"], "palette": colours}}


# Past these the words are a sentence, not a label. Whether they FIT is measured
# when the picture is drawn (``Scene.cut``).
LIMITS = {"topic": 26, "subject": 34, "headline": 60, "verdict": 36, "caption": 46, "title": 44, "note": 64,
          "label": 24, "value": 12, "when": 34, "name": 34, "ticker": 16}


def parse(value):
    """The number a display value prints: ``"−4.74%"`` -> -4.74, ``"$116B"`` -> 116.
    None when it does not hold exactly one."""
    s = str(value or "").replace("−", "-").replace("–", "-").strip()
    found = _NUM.findall(s)
    if len(found) != 1:
        return None
    v = float(found[0].replace(",", ""))
    return -v if s.startswith("-") else v


def numbers(text):
    """Every number in ``text``, unsigned, as ``(value, decimals)``."""
    out = []
    for m in _NUM.findall(_NAMES.sub(" ", str(text or ""))):
        m = m.replace(",", "")
        out.append((float(m), len(m.split(".")[1]) if "." in m else 0))
    return out


def unsupported(shown, source):
    """The numbers in ``shown`` that ``source`` does not hold, as itself or rounded."""
    have = {v for v, _ in numbers(source)}
    bad = []
    for v, places in numbers(shown):
        if v not in have and not any(abs(h - v) <= 0.5 * 10 ** -places + 1e-9 for h in have if h >= 1 or places):
            bad.append(f"{v:g}")
    return bad


def _clean(value):
    return re.sub(r"(?<=\w)'", "’", " ".join(str(value or "").split()))


class _Check:
    def __init__(self, raw, source):
        self.raw, self.source, self.wrong = raw if isinstance(raw, dict) else {}, source, []

    def words(self, value, limit, what, need=False, figure=False):
        s = _clean(value)
        if figure:
            s = s.translate(_MINUS) if s[:1] in "-–" else s
        if not s:
            if need:
                self.wrong.append(f"{what} is empty.")
            return ""
        if len(s) > LIMITS[limit]:
            self.wrong.append(f"{what} is {len(s)} characters; the most is {LIMITS[limit]}: \"{s}\".")
        bad = unsupported(s, self.source)
        if bad:
            self.wrong.append(f"{what} shows {', '.join(bad)}, which is not in the text: \"{s}\".")
        return s

    def figure(self, value, what):
        s = self.words(value, "value", what, need=True, figure=True)
        n = parse(s)
        if s and n is None:
            self.wrong.append(f"{what} must hold one number: \"{s}\".")
        return {"value": s, "number": n if n is not None else 0.0}

    def symbol(self, value, what):
        s = clean_symbol(value)
        if not s:
            self.wrong.append(f"{what} is not a ticker: \"{_clean(value)[:20]}\".")
        return s or ""

    def shapes(self, raw):
        out = []
        for i, sh in enumerate(raw if isinstance(raw, list) else []):
            sh = sh if isinstance(sh, dict) else {}
            row = {k: sh[k] for k in ("fill", "fill2", "stroke") if sh.get(k)}
            if any(not isinstance(v, str) or not _HEX.match(v) for v in row.values()) or not (
                    row.get("fill") or row.get("stroke")):
                self.wrong.append(f"Shape {i + 1} needs a fill or stroke like #1c2f9c.")
                continue
            try:
                subs = kit.path(sh.get("d"))
            except (ValueError, OverflowError) as exc:
                self.wrong.append(f"Shape {i + 1}: {exc}.")
                continue
            if any(not -12 <= v <= 332 for pts, _ in subs for p in pts for v in p):
                self.wrong.append(f"Shape {i + 1} goes outside the 320 x 320 box.")
            row["d"] = sh["d"]
            for k, top in (("width", 40), ("depth", 12)):
                if isinstance(sh.get(k), (int, float)):
                    row[k] = max(0.0, min(float(sh[k]), top))
            out.append(row)
        if len(out) > MAX_SHAPES:
            self.wrong.append(f"The drawing has {len(out)} shapes; the most is {MAX_SHAPES}.")
        return out[:MAX_SHAPES]

    def panel(self, side):
        raw = self.raw.get(side) if isinstance(self.raw.get(side), dict) else {}
        kind, what = raw.get("kind"), f"The {side} panel's"
        out = {"kind": kind, "title": self.words(raw.get("title"), "title", f"{what} title", need=True),
               "note": self.words(raw.get("note"), "note", f"{what} note")}
        if kind == "object":
            out["shapes"] = self.shapes(raw.get("shapes"))
            out["name"] = _clean(raw.get("name"))
            if out["name"] in objects.READY:
                out["shapes"] = []
            elif not out["shapes"]:
                self.wrong.append(f"{what} object must be one of {', '.join(objects.READY)}, or your own shapes.")
            if raw.get("value"):
                out["value"] = self.words(raw["value"], "value", f"{what} figure", figure=True)
        elif kind == "bars":
            rows = [r for r in raw.get("bars") or [] if isinstance(r, dict)]
            if not 2 <= len(rows) <= 5:
                self.wrong.append(f"{what} chart needs 2 to 5 bars.")
            out["bars"] = [{"label": self.words(r.get("label"), "label", f"{what} bar name", need=True),
                            **self.figure(r.get("value"), f"{what} bar"),
                            **({"tone": r["tone"]} if r.get("tone") in BARS else {})} for r in rows[:5]]
            units = {re.sub(r"[\d,.+−\s]", "", r["value"]) for r in out["bars"]}
            if len(units) > 1:
                self.wrong.append(f"{what} bars mix units: {', '.join(sorted(units))}.")
            if out["bars"] and not any(r["number"] for r in out["bars"]):
                self.wrong.append(f"{what} bars are all zero.")
        elif kind == "price":
            out["symbol"] = self.symbol(raw.get("symbol"), f"{what} ticker")
            out["price_name"] = self.words(raw.get("price_name"), "name", f"{what} ticker name", need=True)
            out["period"] = raw.get("period") if raw.get("period") in PERIODS else "month"
        elif kind == "range":
            for k in ("floor", "ceiling", "now"):
                out[k] = self.figure(raw.get(k), f"{what} {k}")
            out["now"]["label"] = self.words(raw.get("now_label"), "label", f"{what} label") or "Now"
            if not out["floor"]["number"] < out["ceiling"]["number"] or not (
                    out["floor"]["number"] <= out["now"]["number"] <= out["ceiling"]["number"]):
                self.wrong.append(f"{what} floor, now and ceiling must be in that order.")
        else:
            self.wrong.append(f"{what} kind must be object, bars, price or range.")
        return out


def check(raw, source, *, eyebrow=None):
    """``(plan, problems)``. The plan is worth drawing only when ``problems`` is empty.

    ``eyebrow`` is the small top line when the caller knows it (a report's own
    name and date); otherwise it is BLOG and the maker's topic."""
    c = _Check(raw, source)
    raw = c.raw
    topic = c.words(raw.get("topic"), "topic", "The topic")
    plan = {"main_point": _clean(raw.get("main_point")), "eyebrow": eyebrow or " · ".join(
        p for p in ("BLOG", topic.upper()) if p),
        "palette": raw.get("palette") if raw.get("palette") in PALETTES else "sky",
        "subject": c.words(raw.get("subject"), "subject", "The subject"),
        "headline": c.words(raw.get("headline"), "headline", "The headline", need=True),
        "left": c.panel("left"), "right": c.panel("right")}
    # The headline already says it: the line above would only say it again.
    if re.sub(r"\s*\(.*?\)", "", plan["subject"]).lower() in plan["headline"].lower():
        plan["subject"] = ""
    if raw.get("palette") not in PALETTES:
        c.wrong.append(f"The colour must be one of {', '.join(PALETTES)}.")
    if not 2 <= len(plan["headline"].split()) <= 9:
        c.wrong.append("The headline must be 3 to 8 words.")
    kinds = [plan["left"]["kind"], plan["right"]["kind"]]
    if kinds.count("object") != 1:
        c.wrong.append("Exactly one side panel must be the object; the other shows the numbers.")
    hero = raw.get("hero") if isinstance(raw.get("hero"), dict) else {}
    if hero.get("value"):
        plan["hero"] = {"value": c.words(hero["value"], "value", "The big number", figure=True),
                        "caption": c.words(hero.get("caption"), "caption", "The big number's caption", need=True)}
    if raw.get("verdict"):
        plan["verdict"] = c.words(raw["verdict"], "verdict", "The gold pill")
    if not plan.get("hero") and not plan.get("verdict"):
        c.wrong.append("The picture needs a big number, a gold pill, or both.")
    tick = [t for t in (raw["tickers"] if isinstance(raw.get("tickers"), list) else []) if isinstance(t, dict)][:3]
    if tick:
        plan["tickers"] = [{"name": c.words(t.get("name"), "ticker", "A ticker name", need=True),
                            "value": c.words(t.get("value"), "value", "A ticker's figure", need=True, figure=True)}
                           for t in tick]
        plan["tickers_when"] = c.words(raw.get("tickers_when"), "when", "The tickers' period", need=True)
    back = raw.get("background") if isinstance(raw.get("background"), dict) else {}
    plan["background"] = {"symbol": c.symbol(back.get("symbol"), "The background ticker"),
                          "name": c.words(back.get("name"), "name", "The background's name", need=True),
                          "period": back.get("period") if back.get("period") in PERIODS else "3 months"}
    return plan, c.wrong


def requests(plan):
    """The price charts a plan needs: ``{place: (symbol, period)}``."""
    out = {"background": (plan["background"]["symbol"], plan["background"]["period"])}
    for side in ("left", "right"):
        if plan[side]["kind"] == "price":
            out[side] = (plan[side]["symbol"], plan[side]["period"])
    return out
