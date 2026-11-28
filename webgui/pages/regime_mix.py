"""Pure ranking model behind the Market Regime membership table on
``/sentiment`` (the Market Regime Console's share table, ``pages/console_regime``)
and the regime vocabulary the Desk shares.

Replaces the percent-stacked area chart that used to live in
``sentiment.build_regime_mix_figure``. The stack was the wrong encoding for this
data and the live numbers say so plainly: over a full session the memberships
barely move (measured 2026-08-14, 78 samples — widest swing 9pp on Balanced,
2pp on Trending, and Breakout pinned at exactly 0.000 all day while still
holding a fifth of the legend). Percent-stacking then *guarantees* the bands
fill the height, so essentially all the ink goes to the part that does not
change, and the two things that did happen were invisible:

  * the lead changed hands once, out of a **0.2pp** gap at the open;
  * Stressed rose from literally zero to 7.5pp by midday.

So this ranks instead. Each regime gets its own row, and each sparkline is
scaled to its OWN range — a 2pp move reads as clearly as a 9pp one, which is the
whole point when the between-regime differences are this static. The footer
carries the leader's margin over the runner-up, a "how firm is this read"
signal the panel never surfaced: at 0.2pp the committed label is very nearly a
coin toss, and ``unclear`` does not cover that (it measures evidence strength,
not how close the top two are).

Deliberate trade-off: the old chart's fixed regime order gave a stable reading
position across repaints, and ranking gives that up. Kept anyway — with five
rows and a lead change being both rare and the most interesting event of the
day, the ORDER is signal rather than noise. Ties break on the fixed order so an
exact tie cannot jitter between repaints.

Pure functions, no NiceGUI import. The inline-SVG panel this module first
drew was superseded by the console's share table, which renders these rows.
"""
from pages.options.theme import THEME
# The ranking, the session slice, the callouts and the vocabulary are
# shared.console_read since 2026-11-28 (the pushed image imports it too);
# only REGIME_COLORS and the hover tables are this tier's own.
from shared import console_read as _cr

# Same 5-color value palette as the rest of /sentiment (config/theme.toml
# [charts]) — imported here rather than from ``sentiment`` because that module
# imports THIS one, and the labels/colors belong with the model that ranks them.
_CH = THEME["charts"]

# Fixed key order. No longer a reading position (the rows are ranked), but still
# the deterministic tie-break, and still the order the service publishes in.
REGIME_ORDER = _cr.REGIME_ORDER
# Mirrors ``sentiment-dashboard/scoring/market_regime.REGIME_DISPLAY``, which the
# webgui cannot import (Tier-1 takes no engine imports).
REGIME_LABELS = _cr.REGIME_LABELS
REGIME_COLORS = {"mean_reversion": _CH["cyan"], "trending": _CH["green"],
                 "breakout": _CH["yellow"], "choppy": _CH["flat"],
                 "crisis": _CH["red"]}

# A one-line gloss under each regime's name on the console's share table — what
# the tape DOES in that regime, which the display word alone does not say
# ("Whipsaw" names the state; "chop, no edge" says what it means for a trade).
# Static copy, not data.
REGIME_NOTES = _cr.REGIME_NOTES
# What a regime at exactly zero says instead — it is not doing its thing at all.
ZERO_NOTE = _cr.ZERO_NOTE
# Below this a share counts as "was at nothing" for the emerging callout.
_EMERGING_FLOOR = _cr.EMERGING_FLOOR

# The hover on the Market Regime word, keyed by the DISPLAYED word — the service
# publishes it with its direction already applied (``regime["label"]``), so the
# key is exactly what the reader sees. Covers the five REGIME_DISPLAY words, every
# direction adornment, and "Unclear"; shared/tests/test_cross_tier_mirrors.py
# fails if the service can print a word this table lacks.
REGIME_PICTURE = {
    "Balanced": "Quiet, two-sided tape: price is sitting at its own average, "
                "trend strength is low, and dealers are dampening moves. Neutral "
                "premium selling — iron condors — fits best.",
    "Trending": "Price is moving with persistence, but the two direction reads "
                "disagree on which way, so no direction is named. Follow the "
                "move once it shows; avoid fading it.",
    "Rallying": "A steep, persistent move higher, confirmed by both the price "
                "slope and the Market Trend score. Follow it; don't sell calls "
                "into it.",
    "Firming": "A steady, gentle climb, confirmed by both the price slope and "
               "the Market Trend score. Follow the direction; avoid fading it.",
    "Retreating": "A steep, persistent move lower, confirmed by both the price "
                  "slope and the Market Trend score. Follow it; don't sell puts "
                  "into it.",
    "Softening": "A steady, gentle decline, confirmed by both the price slope "
                 "and the Market Trend score. Follow the direction; avoid "
                 "fading it.",
    "Breakout": "The range is expanding into new ground. Momentum trades fit; "
                "credit spreads against the move are dangerous.",
    "Breakdown": "The range is expanding to the downside. Momentum favors the "
                 "downside; put credit spreads here are dangerous.",
    "Whipsaw": "Plenty of movement, no progress: failed breaks and two-sided "
               "wicks. The hardest regime — reduce size or stand aside.",
    "Stressed": "Fear is driving the tape: elevated VIX, an inverted volatility "
                "curve, gaps that don't fill. Premium is rich but the risk is "
                "real — defined risk only.",
    "Unclear": "No regime has enough evidence to name. Wait for one to form.",
}


def regime_picture(word):
    """The hover sentence for a displayed regime word, or "" for anything else."""
    return REGIME_PICTURE.get(str(word or "").strip(), "")


# The mark drawn beside the Market Regime word. The four direction words already
# say which way; the arrow repeats it for a glance, so it can never disagree with
# the word. A bare "Trending" is the service declining to name a direction (the
# two direction reads did not agree), and says "mixed" on the label rather than
# only in its hover. Never an arrow on bare Trending: that would pick a side the
# service refused to pick. Keyed by the DISPLAYED word, like REGIME_PICTURE;
# shared/tests/test_cross_tier_mirrors.py pins both to the service's tables.
# The service's word itself is untouched — the hover, the Trade filter's
# reasons and every test key off it.
ARROW_UP, ARROW_DOWN = "▲", "▼"
REGIME_ARROWS = {"Rallying": "▲", "Firming": "▲",
                 "Retreating": "▼", "Softening": "▼"}
MIXED_WORD = "Trending"
MIXED = "mixed"


def regime_arrow(word):
    """▲ / ▼ for a direction word, or "" for anything else."""
    return REGIME_ARROWS.get(str(word or "").strip(), "")


def regime_mixed(word):
    """True for the trending word printed WITHOUT a direction."""
    return str(word or "").strip() == MIXED_WORD


def regime_text(word):
    """The word with its mark, on one line: "▲ Rallying", "Trending · mixed"."""
    w = str(word or "").strip()
    if regime_arrow(w):
        return f"{regime_arrow(w)} {w}"
    if regime_mixed(w):
        return f"{w} · {MIXED}"
    return w


# A session boundary. Same constant as ``sentiment._INTRADAY_GAP_MS`` (4h), and
# the same reason: deltas must be measured from THIS session's open, not from
# whatever the previous session happened to end on. The published history is
# one session (``handlers._record_regime`` loads ``n_days=1``), so this only
# ever fires near a day boundary — but it is one comparison to be right.
SESSION_GAP_SEC = _cr.SESSION_GAP_SEC
# Below this a series is flat to the eye: the dashed "did not move" rule.
_FLAT_EPS = _cr.FLAT_EPS

_safe_frac = _cr.frac            # junk / NaN / inf -> 0.0 (zero IS a reading here)
_memberships = _cr.memberships
session_points = _cr.session_points
series_for = _cr.series_for


def rank_rows(points):
    """Ranked rows for the panel, richest-first:
    ``[{key, label, color, now, change, series, flat}, ...]``.

    The ranking is shared.console_read.rank_rows; ``color`` is this tier's."""
    return [{"key": r["key"], "label": r["label"], "color": REGIME_COLORS[r["key"]],
             "now": r["now"], "change": r["change"], "series": r["series"],
             "flat": r["flat"]} for r in _cr.rank_rows(points)]


regime_note = _cr.regime_note


def callouts(points):
    """``{dominant, biggest_move, emerging}`` — the console's 3-up summary strip
    (shared.console_read.callouts, over this tier's coloured rows)."""
    return _cr.callouts(points, rows=rank_rows(points))


lead_margin = _cr.lead_margin   # (leader_key, margin_now, margin_min)
