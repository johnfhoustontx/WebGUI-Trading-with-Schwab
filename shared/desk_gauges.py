"""The three gauges on the Desk's top strip: Sentiment, Trend, Momentum.

Each ``*_gauge`` function turns readings the Desk already holds into one
gauge's FACTS: its segments, where the needle points, its rim markers and its
hover sentence. Nothing here decides a reading - the words and the bands are
``shared.console_read``'s and the service's - and nothing here draws:
``shared.gauge3d.gauge_svg`` does.

In ``shared/`` since 2026-12-10 so ``/sentiment``, the Desk and the pushed
Market Snapshot image (``services/options_svc/market_console.py``) draw one
gauge from one copy; pure (``shared.gauge3d`` + ``shared.console_read``),
pinned by ``webgui/tests/test_gauges_tier1.py``.

They replaced two score cards and three word tiles on 2026-11-30, by request.
What moved where:

* the Bias word tile went: Sentiment's needle IS the Bias word (one score, the
  same five bands), so two gauges would always point at the same spot;
* the Day / Week / Month meters became a needle (Day) and two rim markers;
* the numbers, the flight word (Climbing ... Diving) and the regime's
  direction word left the tiles and are in each gauge's hover.

A fourth, Regime, was a gauge here until 2026-12-02, when it became five lit
panels in a row (``pages.regime_strip``), by request.
"""
from shared import gauge3d as G
from shared import console_read as _cr

# Left to right, every gauge runs red to green, so the three read alike: the
# left end is the bad one.
SENTIMENT_SEGMENTS = tuple(zip(_cr.BIAS_WORDS, G.BAD_TO_GOOD))
TREND_SEGMENTS = tuple(zip(_cr.TREND_GAUGE_WORDS, G.BAD_TO_GOOD))
MOMENTUM_SEGMENTS = tuple(zip(_cr.MOMENTUM_WORDS, G.BAD_TO_GOOD))

SEGMENTS = {"sentiment": SENTIMENT_SEGMENTS, "trend": TREND_SEGMENTS,
            "momentum": MOMENTUM_SEGMENTS}

# The strip's order, and each gauge's title.
ORDER = ("sentiment", "trend", "momentum")
TITLES = {"sentiment": "SENTIMENT", "trend": "TREND", "momentum": "MOMENTUM"}

NO_READING = "No reading yet."


def _value(arcs, i):
    """The i-th arc's 0-100 value, or None (an arc with no usable reading)."""
    try:
        return _cr.reading(arcs[i].get("value"))
    except (IndexError, AttributeError, TypeError):
        return None


def _horizons(day, week, month):
    """"Day 48 · Week 52 · Month 46", leaving out a horizon with no reading."""
    parts = [f"{name} {v:.0f}" for name, v in
             (("Day", day), ("Week", week), ("Month", month)) if v is not None]
    return " · ".join(parts)


def horizons_line(arcs):
    """"Day 72 · Week 30 · Month 30" under ``/sentiment``'s gauges and the
    pushed image's: every horizon the arcs carry, a dash for one with no usable
    reading - never a 0, which on this scale is a maximally bearish reading.
    (The Desk's hover, ``_horizons``, leaves a missing one out instead.)"""
    parts = []
    for arc in arcs or []:
        if not isinstance(arc, dict):
            continue
        v = _cr.reading(arc.get("value"))
        name = str(arc.get("caption") or "").title()
        parts.append(f"{name} {'—' if v is None else f'{v:.0f}'}")
    return " · ".join(parts)


def _tip(*parts):
    """A hover sentence from its parts, skipping the empty ones."""
    return " ".join(p.strip() if p.strip().endswith((".", "?", "!"))
                    else p.strip() + "." for p in parts if p and p.strip())


def _facts(key, segments, needle, marks=(), tip="", meta=""):
    return {"key": key, "title": TITLES[key], "segments": segments,
            "needle": G.fraction(needle),
            "marks": tuple((letter, G.fraction(pos)) for letter, pos in marks),
            "tip": tip or NO_READING, "meta": meta or ""}


def sentiment_gauge(arcs, pill_text="", picture=""):
    """``arcs`` are the Desk's Day / Week / Month sentiment arcs (0-100);
    ``pill_text`` is its "LEANS BEARISH 4.75" and ``picture`` that word's
    hover sentence."""
    day, week, month = (_value(arcs, i) for i in range(3))

    def pos(v):
        return None if v is None else _cr.band_position(v / 10.0)

    return _facts("sentiment", SENTIMENT_SEGMENTS, pos(day),
                  (("W", pos(week)), ("M", pos(month))),
                  _tip(pill_text.title() if pill_text else "",
                       _horizons(day, week, month), picture)
                  if day is not None else "")


def trend_gauge(arcs, pill_text="", picture="", close=""):
    """``arcs`` are the trend arcs (0-100); ``pill_text`` the flight word
    ("STALLING") and ``picture`` its sentence; ``close`` the off-hours note
    ("AT MON CLOSE"), shown beside the title."""
    day, week, month = (_value(arcs, i) for i in range(3))
    return _facts("trend", TREND_SEGMENTS, _cr.trend_position(day),
                  (("W", _cr.trend_position(week)),
                   ("M", _cr.trend_position(month))),
                  _tip(pill_text.title() if pill_text else "",
                       _horizons(day, week, month), picture)
                  if day is not None else "",
                  meta=close)


def momentum_gauge(derived, picture=""):
    """``derived`` is the composite view's: the service's ``momentum`` word,
    its ``momentum_pos`` and the three-session change it came from."""
    d = derived if isinstance(derived, dict) else {}
    word = str(d.get("momentum") or "").strip()
    pos = G.fraction(d.get("momentum_pos"))
    if pos is None:                 # a payload from before the position
        pos = _cr.word_position(word, _cr.MOMENTUM_WORDS)
    vel = d.get("velocity") if isinstance(d.get("velocity"), dict) else {}
    vals = vel.get("values") if isinstance(vel.get("values"), dict) else {}
    roc = _cr.reading(vals.get("roc_3d"))
    change = "" if roc is None else f"3-session change {roc:+.2f}"
    return _facts("momentum", MOMENTUM_SEGMENTS, pos if word else None,
                  tip=_tip(word, change, picture) if word else "")


def svg(facts, uid_prefix="dg"):
    """The gauge's SVG for one facts dict."""
    return G.gauge_svg(f"{uid_prefix}-{facts['key']}", facts["segments"],
                       facts["needle"], facts["marks"],
                       title=f"{facts['title']} gauge")
