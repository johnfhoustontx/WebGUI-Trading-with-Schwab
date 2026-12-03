"""The Market Regime Console's READ: every pure decision both of its renderers make.

Two renderers draw the console. ``webgui/pages/console*.py`` + ``regime_mix.py``
paint it live on ``/sentiment``, ``/desk`` and ``/symbol`` (Tier 1), and
``services/options_svc/market_console.py`` builds the 30-minute phone image as
HTML strings (Tier 2). Neither can import the other, so until 2026-11-28 each
carried its own copy of every decision below, about 20 functions, kept in step
by a "MIRRORS ..." comment, with only ``REGIME_LABELS`` pinned by a test.

Measured 2026-11-28 by running each pair over one battery, they had drifted:

* the share change and the footer printed ONE decimal on the image ("+10.0pp")
  and two on the page ("+10.00pp"), the app's standard since the two-decimal
  rule;
* a composite that is no reading took the CAUTION tone on the page's YESTERDAY
  tile (amber beside an em-dash) and a flat tone on the image.

What stays with each renderer: the colours. A tone or band KEY comes out of
here; each tier maps it to its own palette (``config/theme.toml [console]``
for the page, ``market_console.PALETTE`` for the image), because the image
deliberately does not restyle itself when the app's theme is edited.

``shared.numeric`` only, so every tier may import it; pinned for Tier 1 by
``webgui/tests/test_console_read_tier1.py``.
"""
from __future__ import annotations

from shared.numeric import parsed_finite

# A finite float, else None: None is how every primitive here says NO DATA,
# which the console draws as a hatched track or an em-dash, never as a zero.
reading = parsed_finite

DASH = "—"
MINUS = "−"        # U+2212, the typographic minus the console prints


def clamp(v, lo, hi):
    return max(lo, min(hi, v))


# ── colour arithmetic (the tiers' palettes differ; the maths does not) ──────
def hex_rgb(value):
    """``'#788ca0'`` -> ``(120, 140, 160)``; anything else is white."""
    h = str(value).lstrip("#")
    if len(h) != 6:
        return 255, 255, 255
    try:
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    except ValueError:
        return 255, 255, 255


def mix(value, other, t):
    """Blend two hex colours, ``t`` of the way from ``value`` to ``other``."""
    a, b = hex_rgb(value), hex_rgb(other)
    return "#%02x%02x%02x" % tuple(
        int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))


# ── score bands ──────────────────────────────────────────────────────────────
# 0-100 score -> band key. The thresholds are FITTED to the design handoff's
# own five readings; the bottom (negative) band is an extrapolation.
BANDS = ((70.0, "positive"), (65.0, "yellow"), (55.0, "olive"), (35.0, "warning"))


def score_band(value):
    """Band key for a 0-100 score; ``"muted"`` for no reading."""
    v = reading(value)
    if v is None:
        return "muted"
    for floor, key in BANDS:
        if v >= floor:
            return key
    return "negative"


def hero_text(value):
    """``(text, band)`` for a card's hero number. No reading is an em-dash in
    the muted band, never a 0 (on a 0-100 score 0 means maximally bearish)."""
    v = reading(value)
    if v is None:
        return DASH, "muted"
    return f"{v:.0f}", score_band(v)


def delta(day, other, label):
    """``(arrow, text, tone)`` for "▲ +13 vs WEEK", tone ``pos`` or ``warn``;
    None when either side is missing."""
    a, b = reading(day), reading(other)
    if a is None or b is None:
        return None
    d = a - b
    if d >= 0:
        return "▲", f"+{d:.0f} vs {label}", "pos"
    return "▼", f"{MINUS}{abs(d):.0f} vs {label}", "warn"


# ── segmented confidence meter ───────────────────────────────────────────────
SEGMENTS = 10


def segmented_cells(confidence, n=SEGMENTS):
    """``[bool] * n``: how many of the meter's cells are lit."""
    c = reading(confidence)
    if c is None:
        return [False] * n
    # Half-UP, not round(): Python rounds halves to even, so round(4.5) == 4
    # while round(5.5) == 6.
    lit = min(n, int(clamp(c, 0.0, 1.0) * n + 0.5))
    return [i < lit for i in range(n)]


# ── bipolar ROC / z meter ────────────────────────────────────────────────────
# The handoff's stated scale (5 for ROC) disagrees with its rendered widths;
# all three widths are self-consistent at 2.5, and the rendering is the source.
BIPOLAR_SCALE = 2.5


def bipolar(value, scale=BIPOLAR_SCALE):
    """``{side, pct, text, tone, value}`` for one signed meter. ``pct`` is a
    share of the FULL track (at most 50, from the centre); ``tone`` is ``pos``,
    ``neg``, or None for no reading."""
    v = reading(value)
    if v is None:
        return {"side": "none", "pct": 0.0, "text": DASH, "tone": None, "value": None}
    sc = reading(scale) or BIPOLAR_SCALE
    if sc <= 0:
        sc = BIPOLAR_SCALE
    return {"side": "right" if v >= 0 else "left",
            "pct": clamp(abs(v) / sc, 0.0, 1.0) * 50.0,
            "text": f"{v:+.2f}", "tone": "pos" if v >= 0 else "neg", "value": v}


# ── diagnostic tags ──────────────────────────────────────────────────────────
def looks_numeric(token):
    return any(ch.isdigit() for ch in token) and not token.strip("+-").isalpha()


def split_tag(text):
    """``"Balanced profile 0.53"`` -> ``("BALANCED PROFILE", "0.53")``. The
    number may sit at either end; ``(label, "")`` when there is none."""
    words = str(text or "").split()
    if not words:
        return "", ""
    if len(words) > 1 and looks_numeric(words[-1]):
        return " ".join(words[:-1]).upper(), words[-1]
    if len(words) > 1 and looks_numeric(words[0]):
        return " ".join(words[1:]).upper(), words[0]
    return " ".join(words).upper(), ""


# ── the Signals tones ────────────────────────────────────────────────────────
# BIAS and SIGNAL carry live_composite.signal_band's two vocabularies; each tile
# is coloured from its OWN word so the colour cannot contradict the text.
WORD_TONE = {"bullish": "pos", "leans bullish": "pos",
             "neutral": "warn",
             "leans bearish": "neg", "bearish": "neg",
             # The words before 2026-11-30, for a payload still in the cache.
             "long": "pos", "strong bull": "pos", "cautious": "warn",
             "short": "neg", "strong bear": "neg"}


def word_tone(word):
    """A BIAS / SIGNAL word -> tone. An em-dash (cold cache) is flat; an
    unknown word falls back to the bull / bear substring read."""
    w = str(word or "").strip().lower()
    if not w or w == DASH:
        return "flat"
    if w in WORD_TONE:
        return WORD_TONE[w]
    if "bull" in w or "long" in w:
        return "pos"
    if "bear" in w or "short" in w:
        return "neg"
    return "warn"


# The MOMENTUM tile's words: which way the 0-10 composite has moved over three
# sessions. A separate read from the band words above, which say where the
# score IS. Until 2026-11-30 one tile captioned "STRENGTH & MOMENTUM" showed
# only the band: "Bearish" on a score that had risen 3.66 in five sessions.
MOMENTUM_TONE = {"rising fast": "pos", "rising": "pos", "flat": "warn",
                 "falling": "neg", "falling fast": "neg"}


def momentum_word(roc, flat, fast):
    """The composite's three-session change as a word, or None for no reading.

    Within ``flat`` of zero is "Flat"; at or beyond ``fast`` it is "... Fast".
    The two thresholds are the caller's (``config/sentiment.toml [momentum]``)."""
    v = reading(roc)
    if v is None:
        return None
    if abs(v) < flat:
        return "Flat"
    word = "Rising" if v > 0 else "Falling"
    return f"{word} Fast" if abs(v) >= fast else word


def momentum_tone(word):
    """A MOMENTUM word -> tone; anything else (the cold-cache dash) is flat."""
    return MOMENTUM_TONE.get(str(word or "").strip().lower(), "flat")


# ── gauge positions (the Desk's strip gauges) ───────────────────────────────
# Where a needle sits on a dial of FIVE EQUAL segments, 0 at the left edge and
# 1 at the right. The segments are equal on the dial and unequal in value (the
# Bias bands are 0-3, 3-5, 5-7, 7-9, 9-10), so a position is piecewise: a
# reading sits as far through its segment as it is through its band.
GAUGE_SEGMENTS = 5
# live_composite.bias_band's cut-offs and words, low to high (pinned by
# shared/tests/test_cross_tier_mirrors.py).
BIAS_CUTS = (3.0, 5.0, 7.0, 9.0)
BIAS_WORDS = ("Bearish", "Leans Bearish", "Neutral", "Leans Bullish", "Bullish")
MOMENTUM_WORDS = ("Falling Fast", "Falling", "Flat", "Rising", "Rising Fast")
# The 0-100 trend score in five equal 20-point bands.
TREND_GAUGE_WORDS = ("Strong Down", "Down", "Flat", "Up", "Strong Up")


def _piecewise(v, edges):
    """``v`` as a 0..1 position over ``len(edges) - 1`` equal segments whose
    value bounds are ``edges`` (ascending). Clamped; None for no reading."""
    v = reading(v)
    if v is None:
        return None
    n = len(edges) - 1
    if v <= edges[0]:
        return 0.0
    if v >= edges[-1]:
        return 1.0
    for i in range(n):
        lo, hi = edges[i], edges[i + 1]
        if v < hi:
            return (i + (v - lo) / (hi - lo)) / n
    return 1.0


def band_position(total):
    """The 0-10 composite's needle position across the five Bias segments."""
    return _piecewise(total, (0.0,) + BIAS_CUTS + (10.0,))


def momentum_position(roc, flat, fast):
    """The three-session change's needle position across the five Momentum
    segments. The outer segments run from ``fast`` to twice ``fast``; a larger
    move pins the needle at the end."""
    return _piecewise(roc, (-2 * fast, -fast, -flat, flat, fast, 2 * fast))


def trend_position(score):
    """The 0-100 trend score's needle position (five equal 20-point bands)."""
    return _piecewise(score, (0.0, 20.0, 40.0, 60.0, 80.0, 100.0))


def word_position(word, words):
    """The centre of ``word``'s segment, or None: for a reading that arrives
    as a word with no number behind it."""
    w = str(word or "").strip().lower()
    for i, name in enumerate(words):
        if name.lower() == w:
            return (i + 0.5) / len(words)
    return None


def band_tone(total):
    """The 0-10 composite's traffic band as a tone: >= 6.5 pos, <= 4.5 neg,
    else warn. No reading is FLAT, never the caution tone."""
    v = reading(total)
    if v is None:
        return "flat"
    if v >= 6.5:
        return "pos"
    if v <= 4.5:
        return "neg"
    return "warn"


def change_tone(change):
    """A signed change string ("+0.30", "−0.30") -> tone; unparseable or
    exactly flat is flat."""
    v = reading(str(change).replace("+", "").replace(MINUS, "-"))
    if v is None:
        return "flat"
    return "pos" if v > 0 else ("neg" if v < 0 else "flat")


# ── divergence ───────────────────────────────────────────────────────────────
DIVERGENCE_BAR_H = 30       # px at a full 10/10 component score


def divergence_bars(detail):
    """``[(label, score, height_px, opacity)]`` for the two-bar mini chart, or
    [] when no divergence was published."""
    d = detail if isinstance(detail, dict) else {}
    hi, lo = d.get("high"), d.get("low")
    if not isinstance(hi, dict) or not isinstance(lo, dict):
        return []
    out = []
    for side, opacity in ((hi, 0.85), (lo, 0.45)):
        score = reading(side.get("score"))
        if score is None:
            return []
        h = max(2, round(clamp(score, 0.0, 10.0) / 10.0 * DIVERGENCE_BAR_H))
        out.append((str(side.get("name") or ""), score, h, opacity))
    return out


def divergence_text(detail):
    """"Market Breadth 10 vs Rotation 5" from the structured pair."""
    bars = divergence_bars(detail)
    if not bars:
        return ""
    return f"{bars[0][0]} {bars[0][1]:.0f} vs {bars[1][0]} {bars[1][1]:.0f}"


# ── the confidence dial ──────────────────────────────────────────────────────
def dial_confidence(v):
    """Clamped to [0, 1]; no reading is None (track only, and an em-dash)."""
    f = reading(v)
    return None if f is None else clamp(f, 0.0, 1.0)


# ── regime ranking ───────────────────────────────────────────────────────────
REGIME_ORDER = ("mean_reversion", "trending", "breakout", "choppy", "crisis")
# Mirrors sentiment-dashboard/scoring/market_regime.REGIME_DISPLAY (pinned by
# shared/tests/test_cross_tier_mirrors.py).
REGIME_LABELS = {"mean_reversion": "Balanced", "trending": "Trending",
                 "breakout": "Breakout", "choppy": "Whipsaw", "crisis": "Stressed"}
# What the tape DOES in each regime, under its name on the share table.
REGIME_NOTES = {"mean_reversion": "TWO-SIDED FLOW",
                "trending": "DIRECTIONAL PERSIST",
                "breakout": "RANGE EXPANSION",
                "choppy": "CHOP · NO EDGE",
                "crisis": "FORCED SELLING"}


ZERO_NOTE = "DORMANT"          # a regime at exactly zero is not doing its thing
EMERGING_FLOOR = 0.005         # below this a share "was at nothing"
SESSION_GAP_SEC = 4 * 60 * 60  # a session boundary
FLAT_EPS = 1e-6                # below this a series is flat to the eye


def frac(v):
    """A membership in [0, 1]; junk, NaN or infinity is 0.0. Zero rather than
    None: a regime scored at nothing IS zero (Breakout sits there all day)."""
    f = reading(v)
    return 0.0 if f is None else clamp(f, 0.0, 1.0)


def memberships(point):
    """The membership dict off a history point, defensively."""
    if not isinstance(point, dict):
        return {}
    m = point.get("memberships")
    return m if isinstance(m, dict) else {}


def _point_ts(point):
    return reading(point.get("ts")) if isinstance(point, dict) else None


def session_points(points):
    """The trailing run of points in the CURRENT session, so "since open" means
    this session's open. A point with no usable timestamp stays with its run."""
    pts = [p for p in (points or []) if isinstance(p, dict)]
    start, prev = 0, None
    for i, p in enumerate(pts):
        ts = _point_ts(p)
        if ts is not None and prev is not None and (ts - prev) > SESSION_GAP_SEC:
            start = i
        if ts is not None:
            prev = ts
    return pts[start:]


def series_for(points, key):
    """One regime's membership series over ``points``."""
    return [frac(memberships(p).get(key)) for p in points]


def rank_rows(points):
    """``[{key, label, now, change, series, flat}]``, richest first; ties break
    on ``REGIME_ORDER`` so a repaint of identical data cannot reorder rows."""
    pts = session_points(points)
    rows = []
    for key in REGIME_ORDER:
        ser = series_for(pts, key)
        span = (max(ser) - min(ser)) if ser else 0.0
        rows.append({"key": key, "label": REGIME_LABELS[key],
                     "now": ser[-1] if ser else 0.0,
                     "change": (ser[-1] - ser[0]) if len(ser) >= 2 else 0.0,
                     "series": ser, "flat": span < FLAT_EPS})
    rows.sort(key=lambda r: (-r["now"], REGIME_ORDER.index(r["key"])))
    return rows


def regime_note(row):
    """The gloss for one ranked row: its dormant note when it holds nothing."""
    if not isinstance(row, dict):
        return ""
    if frac(row.get("now")) <= 0.0:
        return ZERO_NOTE
    return REGIME_NOTES.get(row.get("key"), "")


def lead_margin(points):
    """``(leader_key, margin_now, margin_min)``; ``margin_min`` is the tightest
    the top two got today. All None when there is nothing to rank."""
    pts = session_points(points)
    if not pts:
        return None, None, None
    mins = []
    for p in pts:
        vals = sorted((frac(memberships(p).get(k)) for k in REGIME_ORDER), reverse=True)
        mins.append(vals[0] - vals[1])
    rows = rank_rows(points)
    return rows[0]["key"], (rows[0]["now"] - rows[1]["now"]), min(mins)


def callouts(points, rows=None):
    """``{dominant, biggest_move, emerging}``, each a ranked row or None.

    dominant is the largest share; biggest_move the largest ABSOLUTE change
    since the open; emerging a regime that started at ~nothing and is rising,
    else the largest riser that is not already the biggest move. ``rows`` lets
    a renderer pass its own ranked rows (the page's carry a colour)."""
    rows = rank_rows(points) if rows is None else rows
    if not rows or not session_points(points):
        return {"dominant": None, "biggest_move": None, "emerging": None}
    biggest = max(rows, key=lambda r: abs(r["change"]))
    risers = [r for r in rows if r["change"] > 0]
    from_zero = [r for r in risers
                 if (r["series"][0] if r["series"] else 0.0) <= EMERGING_FLOOR]
    if from_zero:
        emerging = max(from_zero, key=lambda r: r["change"])
    else:
        others = [r for r in risers if r["key"] != biggest["key"]]
        emerging = max(others, key=lambda r: r["change"]) if others else None
    return {"dominant": rows[0], "biggest_move": biggest, "emerging": emerging}


def change_pp(row):
    """``(text, tone)``: "+2.00pp" (pos) / "−8.40pp" (neg), or an em-dash with
    tone None for a band that never moved. Two decimals, the app's standard."""
    if not isinstance(row, dict) or row.get("flat"):
        return DASH, None
    change = reading(row.get("change")) or 0.0
    if change >= 0:
        return f"+{change * 100:.2f}pp", "pos"
    return f"{MINUS}{abs(change) * 100:.2f}pp", "neg"


def footer_summary(points):
    """The one-line reading under the console: leader, margin, dormant bands."""
    rows = rank_rows(points) if session_points(points) else []
    if not rows:
        return "Waiting for the regime classifier"
    _key, margin, tightest = lead_margin(points)
    parts = []
    if len(rows) > 1 and margin is not None:
        parts.append(f"{rows[0]['label']} leads {rows[1]['label']} "
                     f"by {margin * 100:.2f} pp")
    if tightest is not None:
        parts.append(f"tightest spread today {tightest * 100:.2f} pp")
    dormant = [r["label"].lower() for r in rows if r["now"] <= 0.0]
    if dormant:
        parts.append(f"{', '.join(dormant)} dormant")
    return " · ".join(parts)


# ── the Desk's strip, read once (2026-12-03) ────────────────────────────────
# The Desk's top strip (the Sentiment, Trend and Momentum gauges and the lit
# Regime slab) and the NeuralStrike market reports must name the SAME reading.
# On 2026-12-03 they did not: the midday report printed the 0-10 composite as
# "4.27 of 100", gave the trend score with no word and filed it under
# sentiment, read the raw ``score`` where the Desk's needle reads
# ``smoothed_score``, and never mentioned Momentum. The report is written by a
# model from a snapshot its collector takes (outside this repo, on the box), so
# the collector now calls :func:`desk_strip` and the report quotes its words.
# The Desk's own helpers (``pages/sentiment.py``, ``pages/console_regime.py``)
# are thin wrappers over the primitives below, so there is one rule, not two.

# Short state words, one per trend horizon. The five FLIGHT words name the
# direction AND whether there is force behind it, the two axes the classifier
# measures; the rest are the 30-day structural read's older vocabulary.
# MIRRORED in services/options_svc/market_snapshot.py for the phone snapshot,
# pinned by shared/tests/test_cross_tier_mirrors.py.
TREND_SHORT = {
    "bullish": "Climbing", "lack_of_bullishness": "Stalling",
    "neutral": "Circling", "lack_of_bearishness": "Gliding",
    "bearish": "Diving",
    "bull_trend": "BULL", "pullback_in_bull": "PULLBACK",
    "range": "RANGE", "bear_rally": "BEAR RALLY", "bear_trend": "BEAR"}

# The backfill history is one snapshot per COMPLETED session, so the Week
# marker averages five rows, not seven.
WEEK_SESSIONS = 5


def composite_total(snapshot):
    """A composite snapshot's 0-10 total, or None when it is no reading.

    None, not 0.0: a 0.0 is a real, maximally bearish score, and a NaN or an
    infinity would clamp to a confident full reading."""
    if not isinstance(snapshot, dict):
        return None
    comp = snapshot.get("composite")
    return reading(comp.get("total_score")) if isinstance(comp, dict) else None


def latest_composite(live, snaps):
    """The snapshot the strip names: the live one, else the newest backfill
    session. ``/sentiment``'s headline picks the same way."""
    if isinstance(live, dict) and live:
        return live
    snaps = snaps if isinstance(snaps, list) else []
    last = snaps[-1] if snaps else None
    return last if isinstance(last, dict) else None


def composite_avg(snaps, n=None):
    """Mean 0-10 total over the last ``n`` scored sessions (all of them when
    ``n`` is None), rounded to two places; None with no scored session.

    A session scores only with a finite total above zero: the history writes 0
    for a session it could not score."""
    snaps = snaps if isinstance(snaps, list) else []
    scores = [v for v in (composite_total(s) for s in snaps)
              if v is not None and v > 0]
    if n is not None:
        scores = scores[-n:]
    return round(sum(scores) / len(scores), 2) if scores else None


def trend_score(trend):
    """A trend horizon's 0-100 score, or None when it carries none.

    ``smoothed_score`` when the key is present, else ``score``, as the needle
    reads it. ZERO CONFIDENCE is no reading: the service's failure path
    publishes a fully shaped 50.0 at confidence 0.0, and a confident-looking
    neutral must not stand in for a missing read."""
    t = trend if isinstance(trend, dict) else {}
    if reading(t.get("confidence")) == 0.0:
        return None
    v = reading(t.get("smoothed_score", t.get("score")))
    return None if v is None else clamp(v, 0.0, 100.0)


def segment_word(position, words):
    """The word of the segment a 0..1 needle position falls in, or None."""
    p = reading(position)
    if p is None or not words:
        return None
    return words[min(len(words) - 1, max(0, int(p * len(words))))]


def regime_name(regime):
    """The displayed regime word for a ``cache:sentiment:regime`` payload.

    The service's rendered ``label`` wins (it carries the direction word,
    Rallying / Firming / ..., which nothing here could rebuild); then the
    committed KEY's display word; then "Unclear". ``unclear`` does not take
    part: it withholds a weak sample's confidence, never a regime in force."""
    r = regime if isinstance(regime, dict) else {}
    return (r.get("label") or REGIME_LABELS.get(r.get("committed_label"))
            or "Unclear")


def _rounded(v, places=2):
    return None if v is None else round(v, places)


def desk_strip(composite, history, regime):
    """What the Desk's strip shows, as words and numbers, for a report to quote.

    ``composite``, ``history`` and ``regime`` are the payloads of
    ``cache:sentiment:composite``, ``cache:sentiment:history`` and
    ``cache:sentiment:regime`` (a missing or malformed one is no reading).
    Every number keeps the scale the Desk draws it on, stated beside it. A
    field with no reading is None; nothing here invents a neutral."""
    c = composite if isinstance(composite, dict) else {}
    h = history if isinstance(history, dict) else {}
    snaps = h.get("snaps") if isinstance(h.get("snaps"), list) else []
    derived = c.get("derived") if isinstance(c.get("derived"), dict) else {}
    latest = latest_composite(c.get("live"), snaps)
    comp = (latest or {}).get("composite")
    comp = comp if isinstance(comp, dict) else {}

    total = composite_total(latest)
    if total is not None:
        total = clamp(total, 0.0, 10.0)
    bias = str(comp.get("bias") or "").strip() or None
    sentiment = {
        "word": bias, "score": _rounded(total), "scale": "0-10",
        "band": segment_word(band_position(total), BIAS_WORDS),
        "week": composite_avg(snaps, WEEK_SESSIONS),
        "month": composite_avg(snaps)}

    day = derived.get("trend") if isinstance(derived.get("trend"), dict) else {}
    t_day = trend_score(day)
    trend = {
        "word": segment_word(trend_position(t_day), TREND_GAUGE_WORDS),
        "state_word": TREND_SHORT.get(day.get("state")),
        "score": _rounded(t_day), "scale": "0-100",
        "week": _rounded(trend_score(derived.get("trend_7d"))),
        "month": _rounded(trend_score(derived.get("trend_30d_ago")))}

    vel = derived.get("velocity") if isinstance(derived.get("velocity"), dict) else {}
    vals = vel.get("values") if isinstance(vel.get("values"), dict) else {}
    momentum = {"word": str(derived.get("momentum") or "").strip() or None,
                "change_3_sessions": _rounded(reading(vals.get("roc_3d")))}

    r = regime if isinstance(regime, dict) else {}
    key = r.get("committed_label")
    lit = key if key in REGIME_LABELS else None
    regime_out = {"lit": REGIME_LABELS.get(lit), "lit_key": lit,
                  "name": regime_name(r) if r else None}

    return {"sentiment": sentiment, "trend": trend, "momentum": momentum,
            "regime": regime_out}
