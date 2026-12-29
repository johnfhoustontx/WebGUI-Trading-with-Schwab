"""Make a picture for one report or blog entry, and let it out only if it passes.

    plan  ->  the code's rules  ->  draw  ->  a blind look  ->  the check against the text

The maker reads the whole text and sends a plan; ``plan.check`` holds every
number on it to the text; the app draws it. Then a checker that did not make it
sees the picture ALONE and says what it is about, and only after that is it given
the text. A turned-down picture goes back with the reasons, up to ``[pictures]
rounds`` times. When none passes, there is no picture, and the caller uses the
plain card: an off-topic picture is worse than a plain one.

A market report has a layout of its own (``make_report``): code reads its figures
off the page, Claude only writes the short lines, and the same check applies.
"""
import html as _html
import io
import logging
import re
import time

from services import _degrade
from services.pictures import (
    ask, plan as plan_mod, prompts, report_facts, report_plan, report_scene, scene)
from services.pictures import bars as bars_mod
from shared import social_cards

log = logging.getLogger("pictures.studio")

_GONE = re.compile(r"<(script|style|svg|head|nav)\b.*?</\1\s*>|<!--.*?-->", re.S | re.I)
_BREAK = re.compile(r"</(p|div|h[1-6]|li|tr|section|article|table|figure)>|<br\b[^>]*>", re.I)


def settings():
    return social_cards.config()["pictures"]


def available():
    """True when pictures are switched on and this machine can ask Claude."""
    return bool(settings()["enabled"]) and ask.available()


def text_of(document):
    """An HTML document's words, one block a line."""
    t = " ".join(_GONE.sub(" ", str(document or "")).split())
    t = re.sub(r"</t[dh]>", " | ", t, flags=re.I)
    t = re.sub(r"<[^>]+>", " ", _BREAK.sub("\n", t))
    lines = (" ".join(ln.split()) for ln in _html.unescape(t).split("\n"))
    return "\n".join(ln for ln in lines if ln and ln != "|")


def _small(im):
    """The picture at its layout size: what a feed shows, and plenty to read."""
    buf = io.BytesIO()
    im.resize((1200, 630)).save(buf, format="PNG")
    return buf.getvalue()


def _bars(plan, fetch):
    got, wrong = {}, []
    for place, (symbol, period) in plan_mod.requests(plan).items():
        rows = fetch(symbol, period)
        if rows:
            got[place] = rows
        elif place != "background":
            wrong.append(f"There are no prices for {symbol} over a {period}; use another chart.")
    return got, wrong


def _judge(title, text, scene_, cfg, asker):
    png = _small(scene_.im)
    how = dict(model=cfg["check_model"], png=png, timeout=cfg["timeout_sec"])
    blind = asker(prompts.BLIND_SYSTEM, prompts.BLIND_ASK, prompts.BLIND_SCHEMA, **how)
    said = asker(prompts.JUDGE_SYSTEM, prompts.judge(title, text, blind), prompts.JUDGE_SCHEMA, **how)
    good = all(said.get(k) is True for k in ("passes", "on_topic", "numbers_right", "readable"))
    why = [str(p) for p in said.get("problems") or [] if str(p).strip()]
    return good, why or ([] if good else ["The checker turned it down without saying why."]), blind


def _rounds(title, text, plan_of, draw_of, cfg, asker, trail):
    """Plan, draw and check until one passes. ``plan_of(problems, last)`` answers
    ``(raw, plan, problems)``, ``draw_of(plan)`` answers ``(scene, problems)``."""
    began = time.monotonic()
    problems, raw, looks, turn = [], None, 0, 0
    # A plan the code turns down costs one answer, not a look: twice as many
    # plans as pictures are allowed.
    while (looks < cfg["rounds"] and turn < 2 * cfg["rounds"]
           and time.monotonic() - began < 60 * cfg["hold_min"]):
        turn += 1
        raw, plan, problems = plan_of(problems, raw)
        drawn = None
        if not problems:
            drawn, problems = draw_of(plan)
        if not problems:
            problems = [f"These words do not fit and were cut off; use fewer: \"{c}\"."
                        for c in dict.fromkeys(drawn.cut)]
        step = {"round": turn, "plan": raw, "problems": problems}
        trail.append(step)
        if problems:
            log.info("picture for %r, plan %d turned down: %s", title[:60], turn, " ".join(problems))
            continue
        looks += 1
        good, problems, blind = _judge(title, text, drawn, cfg, asker)
        step.update(blind=blind, passed=good, problems=problems, image=drawn.im)
        log.info("picture for %r, look %d: %s %s", title[:60], looks,
                 "passed" if good else "turned down:", "" if good else " ".join(problems))
        if good:
            log.info("picture for %r took %.0fs", title[:60], time.monotonic() - began)
            return drawn.png()
    log.warning("no picture passed for %r in %d looks", title[:60], looks)
    return None


def make(title, text, *, eyebrow=None, extra="", asker=None, fetch=None, trail=None):
    """PNG bytes of a picture that passed, or None. Never raises.

    ``extra`` is words the picture may use that are not in the text (a report's
    date). ``trail``, a list, collects what happened each round."""
    trail = trail if trail is not None else []
    asker, fetch = asker or ask.ask, fetch or bars_mod.fetch
    try:
        cfg = settings()
        text = text[:int(cfg["max_text_chars"])]
        source = "\n".join((title, extra, text))

        def plan_of(problems, last):
            raw = asker(prompts.MAKER, prompts.make(title, text, problems, last),
                        plan_mod.schema(blog=eyebrow is None), model=cfg["model"], timeout=cfg["timeout_sec"])
            return (raw, *plan_mod.check(raw, source, eyebrow=eyebrow))

        def draw_of(plan):
            bars, problems = _bars(plan, fetch)
            return (None, problems) if problems else (scene.draw(plan, bars), [])
        return _rounds(title, text, plan_of, draw_of, cfg, asker, trail)
    except ask.CliUnusable as exc:
        _degrade.degraded("pictures.claude", detail=str(exc)[:200])
        return None
    except Exception:  # noqa: BLE001 -- a picture must never cost the post
        _degrade.degraded("pictures.make")
        return None


def _recent(fetch, tile):
    """The VIX's own daily closes for its pane, ending at the report's reading of it
    (``tile``), or None."""
    if not tile:
        return None
    got = fetch("VIX", "month")
    if not got:
        return None
    closes, now = [r[3] for r in got["rows"]], report_facts.number(tile["value"])
    if now is not None and abs(now - closes[-1]) > 0.004:
        closes.append(now)
    return {"closes": closes, "label": "Since " + got["label"].split(" to ")[0]}


def make_report(title, document, *, asker=None, fetch=None, trail=None):
    """A market report's picture, from the report's own page: PNG bytes, or None
    when the page is not one ``report_facts`` can read. Never raises.

    Its figures are read by code. When Claude is not there, or no wording of
    Claude's passes, the same picture is drawn with the report's own sentences."""
    trail = trail if trail is not None else []
    asker, fetch = asker or ask.ask, fetch or bars_mod.fetch
    try:
        facts = report_facts.read(document)
        if facts is None:
            log.warning("report picture: %r is not a page this can read", str(title)[:60])
            return None
        cfg = settings()
        text = text_of(document)[:int(cfg["max_text_chars"])]
        source = "\n".join((title, facts["date"], facts["as_of"], text))
        keys, line = report_plan.movers(facts), _recent(fetch, report_facts.tile(facts, "VIX"))

        def drawn(plan):
            first = plan["cards"][0]["name"] if plan["cards"] else ""
            return report_scene.draw({**plan, "line": line if first.startswith("VIX") else None})

        def plan_of(problems, last):
            raw = asker(prompts.REPORT_MAKER, prompts.report(title, text, facts, keys, problems, last),
                        report_plan.schema(facts), model=cfg["model"], timeout=cfg["timeout_sec"])
            return (raw, *report_plan.check(raw, source, facts))
        try:
            png = _rounds(title, text, plan_of, lambda plan: (drawn(plan), []), cfg, asker, trail)
        except ask.CliUnusable as exc:
            _degrade.degraded("pictures.claude", detail=str(exc)[:200])
            png = None
        return png or drawn(report_plan.plain(facts)).png()
    except Exception:  # noqa: BLE001 -- a picture must never cost the post
        _degrade.degraded("pictures.make_report")
        return None
