"""Tests for the pushed Market Regime Console (``market_console``).

The module draws what ``/sentiment`` draws: since 2026-12-10 its gauges are
``shared.desk_gauges``'s and its regime slabs ``shared.regime_slabs``'s, the
page's own code. These tests pin the decisions that would silently drift or
silently lie — the score bands, the "no reading" path, the scale, the gauges
being the page's, and the slab lit for the committed regime.
Cosmetic coordinates are deliberately NOT pinned (a nudge should not turn the
suite red).
"""
import datetime as dt
import re

import pytest

from services.options_svc import market_console as mc
from shared import desk_gauges as DG
from shared import regime_slabs as SL


# --- score bands (MIRRORS console.score_band) --------------------------------

@pytest.mark.parametrize("value,band", [
    (73, "positive"), (70, "positive"), (68, "yellow"), (65, "yellow"),
    (60, "olive"), (55, "olive"), (53, "warning"), (35, "warning"),
    (20, "negative"), (0, "negative"), (None, "muted"), ("junk", "muted"),
])
def test_score_band_reproduces_the_tier1_thresholds(value, band):
    assert mc.score_band(value) == band


def test_band_hex_never_returns_none():
    for key in ("positive", "yellow", "olive", "warning", "negative", "muted",
                "nonsense"):
        assert mc.band_hex(key).startswith("#")


# --- hero colour -------------------------------------------------------------

def test_hero_parts_missing_reads_an_em_dash_not_a_zero():
    """A 0 on a 0-100 score means 'maximally bearish', not 'no reading'."""
    text, hexv = mc.hero_parts(None)
    assert text == "—" and hexv == mc.PALETTE["text_dim"]
    assert mc.hero_parts(57.93)[0] == "58"


# --- the gauges are the page's ----------------------------------------------

ARCS = [{"caption": "DAY", "value": 35.2}, {"caption": "WEEK", "value": 42.0},
        {"caption": "MONTH", "value": 47.0}]


def test_the_sentiment_card_draws_the_pages_own_gauge():
    """The picture's dial is ``shared.desk_gauges``'s SVG for the same reading,
    byte for byte: the code ``/sentiment``'s card calls."""
    html = mc.sentiment_card_html(ARCS, "Leans Bearish", "3.47", 0.5)
    want = DG.svg(DG.sentiment_gauge(ARCS, "LEANS BEARISH 3.47"), mc.GAUGE_UID)
    assert want in html


def test_the_trend_and_momentum_cards_draw_the_pages_own_gauges():
    html = mc.trend_card_html(ARCS, "Gliding", "", "")
    assert DG.svg(DG.trend_gauge(ARCS, "GLIDING"), mc.GAUGE_UID) in html
    derived = {"momentum": "Rising", "momentum_pos": 0.7,
               "velocity": {"values": {"roc_3d": 1.23}}}
    sig = mc.signals_card_html(mc.signal_rows("Neutral", "Rising", 5.0, 4.0),
                               {"roc_3d": 1.23}, None, derived=derived)
    assert DG.svg(DG.momentum_gauge(derived), mc.GAUGE_UID) in sig


def test_the_page_hover_sentence_does_not_change_the_drawing():
    """The page passes each word's hover sentence and the image passes none;
    the needle and the rim must not depend on it, or the two would differ."""
    a = DG.svg(DG.sentiment_gauge(ARCS, "NEUTRAL 5.04"), "ms")
    b = DG.svg(DG.sentiment_gauge(ARCS, "NEUTRAL 5.04", "A sentence."), "ms")
    assert a == b


def test_horizons_line_dashes_a_missing_reading_never_zero():
    line = mc.horizons_line([{"caption": "DAY", "value": 35.2},
                             {"caption": "WEEK", "value": None},
                             {"caption": "MONTH", "value": float("nan")}])
    assert line == "Day 35 · Week — · Month —"


# --- segmented + bipolar meters ---------------------------------------------

def test_segmented_cells_round_half_up():
    """round() is banker's — round(4.5)==4 while round(5.5)==6, so a meter whose
    midpoint flips on the parity of the cell count is a surprise nobody wants."""
    assert sum(mc.segmented_cells(0.45)) == 5
    assert sum(mc.segmented_cells(0.55)) == 6
    assert sum(mc.segmented_cells(0.9)) == 9
    assert sum(mc.segmented_cells(None)) == 0
    assert sum(mc.segmented_cells(3.0)) == mc.SEGMENTS


def test_bipolar_geometry_is_a_share_of_the_full_track():
    """``pct`` starts at the centre, so it reaches at most 50% of the track."""
    assert mc.bipolar_geometry(1.63)["side"] == "right"
    assert round(mc.bipolar_geometry(1.63)["pct"], 1) == 32.6
    assert round(mc.bipolar_geometry(0.48)["pct"], 1) == 9.6
    left = mc.bipolar_geometry(-0.69)
    assert left["side"] == "left" and left["text"] == "-0.69"
    assert mc.bipolar_geometry(99)["pct"] == 50.0
    none = mc.bipolar_geometry(None)
    assert none["side"] == "none" and none["text"] == "—"


# --- Signals -----------------------------------------------------------------

def test_signal_rows_colour_each_cell_from_its_own_word():
    """Bias and Momentum are different reads with different vocabularies, so
    each is toned from its own word: a low score that is climbing is red
    beside green."""
    rows = {r["key"]: r
            for r in mc.signal_rows("Leans Bearish", "Rising", 7.0, 6.0)}
    assert [r for r in rows] == ["bias", "momentum", "yesterday", "change"]
    assert rows["bias"]["tone"] == "neg"
    assert rows["momentum"]["tone"] == "pos"
    assert rows["momentum"]["label"] == "MOMENTUM"
    for word, tone in (("Bullish", "pos"), ("Leans Bullish", "pos"),
                       ("Neutral", "warn"), ("Bearish", "neg")):
        assert mc.signal_rows(word, None, 7.0, 6.0)[0]["tone"] == tone, word
    # No momentum word (too little history) is a dash at the flat tone.
    cold = mc.signal_rows("Neutral", None, 7.0, 6.0)[1]
    assert (cold["value"], cold["tone"]) == ("—", "flat")
    assert rows["yesterday"]["value"] == "6.00" and rows["yesterday"]["tone"] == "warn"
    assert rows["change"]["value"] == "+1.00" and rows["change"]["tone"] == "pos"


def test_signal_rows_without_a_prior_session_are_dashes_not_a_band():
    rows = {r["key"]: r for r in mc.signal_rows("Neutral", "Flat", 5.04, None)}
    assert rows["yesterday"]["value"] == "—" and rows["yesterday"]["tone"] == "flat"
    assert rows["change"]["value"] == "—" and rows["change"]["tone"] == "flat"


def test_signals_card_counts_only_the_cells_that_actually_read():
    html = mc.signals_card_html(
        mc.signal_rows("Neutral", "Flat", 5.04, None), {}, None)
    # Momentum reads; Yesterday and Change have no prior session.
    assert "1 READS" in html
    # No LIVE claim in a still frame — freshness is the header's job.
    assert "READS · LIVE" not in html


def test_signals_card_drops_the_bias_cell_and_names_the_momentum_change():
    """Bias is the Sentiment gauge's own pill since 2026-12-10, as on the page."""
    html = mc.signals_card_html(
        mc.signal_rows("Leans Bearish", "Rising", 3.47, 3.63),
        {"roc_3d": 1.234}, None, derived={"momentum": "Rising"})
    assert "LEANS BEARISH" not in html and ">BIAS<" not in html
    assert "RISING" in html and "3-SESSION CHANGE +1.23" in html
    assert "YESTERDAY" in html and "3.63" in html
    assert mc.momentum_change({}) == "" and mc.momentum_change(None) == ""


def test_signals_card_renders_the_three_signed_meters_and_the_divergence():
    html = mc.signals_card_html(
        mc.signal_rows("Neutral", "Flat", 5.04, 5.16),
        {"roc_3d": -0.69, "roc_5d": -0.66, "z_20d": -0.2266},
        {"high": {"name": "VIX Complex", "score": 8.0},
         "low": {"name": "Market Breadth", "score": 2.0}})
    assert "3D ROC" in html and "5D ROC" in html and "20D Z" in html
    assert "-0.69" in html and "-0.23" in html
    assert "DIVERGENCE · LOW CONVICTION" in html
    assert "VIX Complex 8 vs Market Breadth 2" in html


def test_divergence_bars_are_proportional_and_all_or_nothing():
    bars = mc.divergence_bars({"high": {"name": "A", "score": 10},
                               "low": {"name": "B", "score": 5}})
    assert bars[0][2] == mc.DIVERGENCE_BAR_H
    assert bars[1][2] == round(mc.DIVERGENCE_BAR_H / 2)
    assert mc.divergence_bars({"high": {"name": "A"}, "low": {"name": "B", "score": 5}}) == []
    assert mc.divergence_bars(None) == [] and mc.divergence_text(None) == ""


# --- the sentiment and trend cards -----------------------------------------

def test_sentiment_card_keeps_the_0_10_composite_inside_the_pill():
    """The gauge and the horizons are 0-100; the 0-10 composite appears ONLY
    inside the pill, labelled by the word beside it."""
    html = mc.sentiment_card_html(
        [{"caption": "DAY", "value": 50.4}, {"caption": "WEEK", "value": 57.0},
         {"caption": "MONTH", "value": 53.0}], "Neutral", "5.04", 0.9,
        size="0.85x")
    assert "NEUTRAL 5.04" in html
    assert "Day 50 · Week 57 · Month 53" in html
    assert "SCALE 0—100" in html and "90.00%" in html
    assert "POSITION SIZE" in html and "0.85x" in html


def test_sentiment_card_without_a_size_or_confidence_says_so_quietly():
    html = mc.sentiment_card_html(ARCS, None, "—", None)
    assert "POSITION SIZE" not in html          # no row, not a fake "1.00x"
    assert "MODEL CONFIDENCE" in html and ">—</span>" in html


def test_trend_card_carries_the_verdict_and_guidance():
    html = mc.trend_card_html(
        [{"caption": "DAY", "value": 58}, {"caption": "WEEK", "value": 80},
         {"caption": "MONTH", "value": 89}], "Neutral", "Neutral",
        "Balance — sell premium (iron condors/straddles), fade extremes.")
    assert "NEUTRAL" in html and "sell premium" in html
    assert "Day 58 · Week 80 · Month 89" in html


# --- the regime tile (shared.regime_slabs) ----------------------------------

def _lit(html):
    """The display names of the slabs drawn lit."""
    return re.findall(r'<div class="cn-slab cn-slab-lit".*?'
                      r'class="cn-slab-n">([^<]*)<', html, re.S)


def test_the_tile_lights_the_committed_regime_and_only_it():
    html = mc.regime_tile_html({"committed_label": "crisis", "label": "Stressed"})
    assert _lit(html) == ["Stressed"]
    assert (html.count('<div class="cn-slab"')
            + html.count('<div class="cn-slab cn-slab-lit"')) == 5


def test_the_tile_lights_nothing_without_a_commit():
    """The page shows no lit slab while the classifier has committed to none."""
    for regime in (None, {}, {"committed_label": None, "label": "Unclear"},
                   {"committed_label": "nonsense"}):
        assert _lit(mc.regime_tile_html(regime)) == []


def test_the_slab_colours_are_the_shared_ones():
    face, glow, floor, icon = mc.slab_style("breakout")
    assert face == SL.LIT["breakout"] and glow == SL.GLOW["breakout"]
    assert floor == SL.FLOOR["breakout"] and icon == SL.ICONS["breakout"]
    html = mc.regime_tile_html({"committed_label": "breakout"})
    assert SL.LIT["breakout"][0] in html and SL.DIM["crisis"][0] in html


def test_trending_down_is_red_and_trending_without_a_direction_is_grey():
    """The page's rule: a falling Trending wears the loss red, a Trending with
    no named direction the neutral grey, a rising one its own green."""
    down, _g, _f, icon_down = mc.slab_style("trending", SL.DOWN)
    mixed, _g, _f, icon_mixed = mc.slab_style("trending", SL.MIXED)
    up = mc.slab_style("trending", SL.UP)[0]
    assert up == SL.LIT["trending"]
    assert len({down, mixed, up}) == 3
    assert (icon_down, icon_mixed) == ("trending_down", "trending_flat")
    want = tuple("#%02x%02x%02x" % c for c in SL.tone_face(
        mc._hex_rgb(mc.PALETTE["trend_down"])))
    assert down == want


def test_the_trending_tones_mirror_the_themes_semantic_colours():
    """PALETTE carries its own hex (Tier 2 cannot read the page's theme
    module); this pins it to config/theme.toml [semantic]."""
    import tomllib
    from repo_paths import REPO_ROOT
    theme = tomllib.loads((REPO_ROOT / "config" / "theme.toml")
                          .read_text(encoding="utf-8"))["semantic"]
    assert mc.PALETTE["trend_down"].lower() == theme["negative"].lower()
    assert mc.PALETTE["trend_mixed"].lower() == theme["neutral"].lower()


def test_the_tile_takes_its_tone_from_the_regime_word():
    """The service's label carries the direction word, as on the page."""
    def face(word):
        return mc.regime_tile_html({"committed_label": "trending",
                                    "label": word})
    assert mc.slab_style("trending", SL.DOWN)[0][0] in face("Retreating")
    assert mc.slab_style("trending", SL.MIXED)[0][0] in face("Trending")
    assert SL.LIT["trending"][0] in face("Rallying")


def test_the_tile_names_the_page_link_and_no_share_table():
    """By request (2026-12-10) the share, lead and tags stay on the page and
    the image names where they are."""
    html = mc.regime_tile_html({"committed_label": "crisis"},
                               "https://app.neuralstrike.co/sentiment")
    assert "app.neuralstrike.co/sentiment" in html
    assert "https://" not in html
    assert "REGIME SHARE" in html            # the line naming the link
    plain = mc.regime_tile_html({"committed_label": "crisis"})
    assert "REGIME SHARE" not in plain


def test_the_icon_font_is_found_or_the_pictures_are_left_out(monkeypatch):
    """Never the icon's NAME printed where its picture should be."""
    monkeypatch.setattr(mc, "_ICON_FONT", "")
    html = mc.regime_tile_html({"committed_label": "crisis"})
    assert "cn-slab-ico" not in html and "trending_down" not in html
    assert "@font-face" not in html
    monkeypatch.setattr(mc, "_ICON_FONT", "file:///x/icons.woff2")
    html = mc.regime_tile_html({"committed_label": "crisis"})
    assert html.count('class="cn-slab-ico"') == 5
    assert "file:///x/icons.woff2" in html


# --- transition line (the one deliberate addition to the mirror) ------------

def test_transition_renders_display_labels_not_raw_keys():
    """A "mean_reversion → trending" reaching a phone is the bug the regime
    rename exists to prevent."""
    line = mc.transition_line(
        {"transition": {"from": "mean_reversion", "to": "trending",
                        "progress": 0.6}})
    assert line == "Balanced → Trending · 60%"
    assert "mean_reversion" not in line


def test_transition_carries_the_direction_word():
    line = mc.transition_line(
        {"direction": 1, "direction_strong": True,
         "transition": {"from": "mean_reversion", "to": "trending"}})
    assert line == "Balanced → Rallying"


def test_transition_absent_renders_nothing():
    assert mc.transition_line({}) == ""
    assert mc.transition_line({"transition": None}) == ""
    assert mc.transition_line("nope") == ""


def test_transition_unknown_key_still_renders():
    assert "nonsense" in mc.transition_line(
        {"transition": {"from": "nonsense", "to": "trending"}})


# --- header chips + footer ---------------------------------------------------

def test_as_of_flips_to_stale_past_three_missed_cycles():
    now = dt.datetime(2026, 8, 18, 2, 0, tzinfo=dt.timezone.utc)
    fresh, stale_a = mc.as_of_parts("2026-08-18T01:59:00+00:00", now)
    assert "LIVE" in fresh and stale_a is False
    old, stale_b = mc.as_of_parts("2026-08-18T01:30:00+00:00", now)
    assert "STALE" in old and stale_b is True


def test_as_of_missing_is_no_data_never_a_confident_time():
    text, stale = mc.as_of_parts(None)
    assert text == "NO DATA" and stale is True
    assert mc.as_of_parts("not-a-date")[0] == "NO DATA"


def test_session_chip_never_raises_and_names_a_session():
    assert mc.session_chip(dt.datetime(2026, 8, 15, 10, 0)).startswith("US EQUITIES")
    assert mc.session_chip("nonsense") == "US EQUITIES"


def test_footer_summary_names_the_leader_the_margin_and_the_dormant():
    pts = [{"ts": 1, "memberships": {"trending": 0.4, "crisis": 0.3,
                                     "breakout": 0.0}},
           {"ts": 2, "memberships": {"trending": 0.5, "crisis": 0.3,
                                     "breakout": 0.0}}]
    line = mc.footer_summary(pts)
    # Two decimals since 2026-11-28: the image now prints what the page prints.
    assert "Trending leads Stressed by 20.00 pp" in line
    assert "tightest spread today 10.00 pp" in line
    assert "balanced, breakout, whipsaw dormant" in line
    assert mc.footer_summary([]) == "Waiting for the regime classifier"


# --- assembly ----------------------------------------------------------------

def test_console_html_renders_every_section_in_the_pages_order():
    html = mc.console_html({
        "sent_arcs": [{"caption": "DAY", "value": 50}],
        "trend_arcs": [{"caption": "DAY", "value": 58}],
        "bias": "Neutral", "total": "5.04", "confidence": 0.9, "size": "1.00x",
        "trend_short": "Neutral", "trend_verdict": "Neutral",
        "trend_guidance": "Balance.",
        "signal_rows": mc.signal_rows("Neutral", "Flat", 5.04, 5.16),
        "velocity_values": {"roc_3d": -0.69},
        "momentum_derived": {"momentum": "Flat"},
        "divergence_detail": None,
        "regime": {"label": "Trending", "committed_label": "trending"},
        "regime_points": [{"ts": 1, "memberships": {"trending": 0.4}}],
        "page_url": "https://app.neuralstrike.co/sentiment",
        "as_of": None, "session": "US EQUITIES · RTH",
    })
    assert html.index("MARKET READ") < html.index("</div><div class=\"cn-cards\">")
    # Search past the header: its eyebrow lists the same section words.
    body = html[html.index('class="cn-cards"'):]
    order = ["MARKET SENTIMENT", "MARKET TREND", "SIGNALS", ">REGIME<",
             "app.neuralstrike.co/sentiment", "NOT INVESTMENT ADVICE"]
    positions = [body.index(s) for s in order]
    assert positions == sorted(positions)
    # The retired regime block does not come back.
    for gone in ("REGIME IDENTIFIED", "cn-tagcard", "cn-sharecard", "DOMINANT",
                 "cn-dial"):
        assert gone not in html, gone


def test_console_html_never_raises_on_an_empty_ctx():
    for ctx in (None, {}, {"regime_points": None, "signal_rows": None}):
        assert mc.console_html(ctx).startswith('<div class="cn">')


def test_console_html_escapes_hostile_text():
    html = mc.console_html({"trend_guidance": "<script>x</script>",
                            "regime": {"label": "<b>x</b>"}})
    assert "<script>" not in html and "&lt;script&gt;" in html
