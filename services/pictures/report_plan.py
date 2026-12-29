"""The words on a report's picture: chosen by Claude, or the report's own.

Every figure comes from ``report_facts`` and is put here by code. Claude is asked
only to shorten and to choose: a headline that fits, which object stands for the
story, which movers to show, four short risks. ``check`` holds what it sent to the
report. ``plain`` makes the same plan with no Claude at all, from the report's own
sentences, so every report gets this picture even when Claude is not available.
"""
import re

from services.pictures import objects, report_facts as rf
from services.pictures.plan import _clean, unsupported

# What each object may stand for: the words its tile's name must hold. The arrows
# stand for any tile, in the direction it moved.
OBJECTS = ("chip", *[n for n in objects.READY if n != "chip"])
LIMITS = {"headline": 44, "subtitle": 72, "thesis": 48, "note": 28, "title": 30, "detail": 26}
MOST_MOVERS, MOST_RISKS = 4, 4
FITS = 80                                    # the report's own sentence, whole, in a panel


def _obj(props, required=None):
    return {"type": "object", "additionalProperties": False, "properties": props,
            "required": list(required if required is not None else props)}


_T = {"type": "string"}


def schema(facts):
    return _obj({
        "main_point": {"type": "string", "description": "the report's single main point, in one sentence"},
        "headline": _T, "subtitle": _T, "thesis": _T,
        "focus": {"type": "string", "enum": [t["name"] for t in facts["tiles"]]},
        "object": {"type": "string", "enum": list(OBJECTS)},
        "sp_note": _T, "nasdaq_note": _T,
        "movers": {"type": "array", "items": {"type": "string", "enum": [m["key"] for m in movers(facts)] or [""]}},
        "risks": {"type": "array", "items": _obj({"title": _T, "detail": _T})},
    })


def movers(facts):
    """What may stand in the front row: the report's stocks, or its sectors."""
    if facts["movers"]:
        return [{**m, "key": m["ticker"]} for m in facts["movers"]]
    out = []
    for s in facts["sectors"]:
        name = re.sub(r"\s*\([A-Z.]+\)$", "", s["name"])
        out.append({"key": name, "name": name, "ticker": "", "last": "", "change": s["change"]})
    return out


def _chips(facts):
    """The chip stocks among the report's stocks: the only ones that may stand round the chip."""
    return [m for m in movers(facts) if m.get("group") == "Chips"]


def _row(facts, focus, picked):
    """``movers`` and the line that says what they are and since when."""
    chips = _chips(facts)
    if "chip" in focus["name"].lower() and len(chips) >= 2:
        chips = sorted(chips, key=lambda m: -abs(rf.number(m["change"]) or 0))[:3]
        return {"movers": chips, "as_chips": True, "movers_note": f"Chip stocks {facts['movers_when']}".strip()}
    named = f"Big Ten stocks {facts['movers_when']}".strip() if facts["movers"] else (
        "Sectors this week" if facts["kind"] == "weekly" else "Sectors")
    others = [m for m in picked if m["ticker"] or m["change"] != focus["change"]]    # not the object again
    return {"movers": others[:MOST_MOVERS], "as_chips": False, "movers_note": named}


def _ends(rows):
    """The two that fell or rose the most and the two at the other end, in order."""
    rows = sorted(rows, key=lambda r: rf.number(r["change"]) or 0)
    return rows if len(rows) <= MOST_MOVERS else rows[:2] + rows[-2:]


def _short(text, most):
    """A sentence without its tail clause, when it is long. Only a clause that hangs
    off a finished sentence goes; a cut at any comma could change what it says."""
    s = _clean(text).rstrip(".")
    for mark in (", while ", "; ", ", extending ", ", holding ", ", building ", ", and the "):
        if len(s) > most and mark in s:
            s = s.split(mark)[0]
    return s


def _day_part(when):
    m = re.match(r"((?:Mon|Tue|Wed|Thu|Fri|Sat|Sun) [A-Z][a-z]{2} \d{1,2})(?:, (\d{1,2}:\d{2})(?:-\d{1,2}:\d{2})? ([ap])\.m\.)?",
                 when or "")
    if not m:
        return ""
    return m.group(1) + (f", {m.group(2)} {m.group(3).upper()}M CT" if m.group(2) else "")


def _frame(facts):
    """The part of the plan that is figures: the same whoever chose the words."""
    a, b = rf.index_tile(facts, "S&P 500"), rf.index_tile(facts, "Nasdaq-100")
    left = [t for t in facts["tiles"] if t is not a and t is not b]
    vix = next((t for t in left if t["name"].startswith("VIX")), None)
    even = next((t for t in left if "equal-weight" in t["name"].lower()), None)
    stamp = " • ".join(p for p in (facts["label"], facts["date"], facts["as_of"]) if p).upper()
    first = facts["calls"][0]
    grade = facts.get("grade")
    sure = facts["thesis"]["confidence"]
    if grade and grade["hit"]:
        dial = {"dial": (grade["letter"], float(grade["hit"])), "dial_word": "GRADE"}
    else:
        dial = {"dial": (f"{sure or first['confidence']}%", sure or first["confidence"]), "dial_word": "CONFIDENCE"}
    return {"stamp": stamp, "a": {**a, "number": rf.number(a["change"]) or 0.0},
            "b": {**b, "number": rf.number(b["change"]) or 0.0},
            "cards": [t for t in (vix, even) if t], "left": left, "thesis": dial, "mood": facts["desk"]}


def _finish(plan, facts, focus):
    """The focus is not shown twice: the cards take the tiles that are left."""
    spare = [t for t in plan.pop("left") if t is not focus and t not in plan["cards"]]
    plan["cards"] = ([t for t in plan["cards"] if t is not focus] + spare)[:2]
    return plan


def _default_object(facts, focus):
    if "chip" in focus["name"].lower():
        return "chip"
    return "falling arrow" if (rf.number(focus["change"]) or 0) < 0 else "rising arrow"


def plain(facts):
    """The whole plan from the report's own words."""
    p = _frame(facts)
    title = _clean(facts["headline"]).rstrip(".")
    head, mark, tail = title.partition(": ")
    p["headline"], p["subtitle"] = (head, tail[:1].upper() + tail[1:]) if mark and len(head) <= 60 else (_short(title, 60), "")
    top = next((c for c in facts["calls"] if c["confidence"] == facts["thesis"]["confidence"]), None)
    call = top or facts["calls"][0]
    if (facts.get("grade") or {}).get("hit"):
        p["thesis"].update(title="THE CALLS", text=f"Our early calls were right {facts['grade']['hit']}% of the time")
    else:
        p["thesis"].update(title="MAIN CALL" if top else "TOP CALL", text=_short(call["text"], 90),
                           dial=(f"{call['confidence']}%", call["confidence"]))
    focus = rf.tile(facts, "chip") or p["left"][0]
    p["focus"] = {**focus, "object": _default_object(facts, focus)}
    p.update(_row(facts, focus, _ends([m for m in movers(facts) if "chip" not in m["name"].lower()])))
    rows = [{"title": r, "detail": ""} for r in (_short(r, 60) for r in facts["risks"]) if len(r) <= FITS]
    dated = [{"title": _short(e["what"], 60), "detail": _day_part(e["when"])}
             for e in sorted(facts["events"], key=lambda e: e["weight"] != "Key") if _day_part(e["when"])]
    dated = [r for r in dated if len(r["title"]) <= FITS]
    rows = rows[:3] + dated[:MOST_RISKS - len(rows[:3])]
    p["risks"] = rows[:MOST_RISKS]
    return _finish(p, facts, focus)


def check(raw, source, facts):
    """``(plan, problems)`` from what the maker sent."""
    raw = raw if isinstance(raw, dict) else {}
    wrong = []

    def words(value, limit, what, need=False):
        s = _clean(value)
        if not s and need:
            wrong.append(f"{what} is empty.")
        if len(s) > LIMITS[limit]:
            wrong.append(f"{what} is {len(s)} characters; the most is {LIMITS[limit]}: \"{s}\".")
        bad = unsupported(s, source)
        if bad:
            wrong.append(f"{what} shows {', '.join(bad)}, which is not in the report: \"{s}\".")
        return s

    p = _frame(facts)
    p["main_point"] = _clean(raw.get("main_point"))
    p["headline"] = words(raw.get("headline"), "headline", "The headline", True)
    p["subtitle"] = words(raw.get("subtitle"), "subtitle", "The line under the headline", True)
    p["thesis"].update(title="THE WEEK" if facts.get("grade") else "MAIN CALL",
                       text=words(raw.get("thesis"), "thesis", "The thesis", True))
    p["a"]["note"] = words(raw.get("sp_note"), "note", "The S&P 500 note")
    p["b"]["note"] = words(raw.get("nasdaq_note"), "note", "The Nasdaq-100 note")
    focus = next((t for t in facts["tiles"] if t["name"] == raw.get("focus")), None)
    if focus is None or focus in (rf.index_tile(facts, "S&P 500"), rf.index_tile(facts, "Nasdaq-100")):
        wrong.append("The focus must be one of the report's tiles, and not one of the two roads.")
        focus = rf.tile(facts, "chip") or p["left"][0]
    thing, move = raw.get("object"), rf.number(focus["change"]) or 0
    if thing not in OBJECTS:
        wrong.append(f"The object must be one of {', '.join(OBJECTS)}.")
        thing = _default_object(facts, focus)
    if (thing == "chip") != ("chip" in focus["name"].lower()):
        wrong.append("The chip stands for the chip stocks tile, and only for it.")
    if (thing == "falling arrow" and move > 0) or (thing == "rising arrow" and move < 0):
        wrong.append(f"The {thing} points the wrong way: {focus['name']} moved {focus['change']}.")
    p["focus"] = {**focus, "object": thing}
    by_key = {m["key"]: m for m in movers(facts)}
    picked = [by_key[k] for k in dict.fromkeys(raw.get("movers") or []) if k in by_key]
    p.update(_row(facts, focus, picked))
    if by_key and not p["as_chips"] and not 3 <= len(picked) <= MOST_MOVERS:
        wrong.append("Name 3 or 4 different movers from the report's own list.")
    rows = [r for r in raw.get("risks") or [] if isinstance(r, dict)][:MOST_RISKS]
    if len(rows) < 3:
        wrong.append("Give 3 or 4 catalysts or risks.")
    p["risks"] = [{"title": words(r.get("title"), "title", "A risk", True),
                   "detail": words(r.get("detail"), "detail", "A risk's detail")} for r in rows]
    return _finish(p, facts, focus), wrong
