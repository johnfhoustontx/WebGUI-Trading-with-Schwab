"""Pure-transform tests for the Sentiment page."""
import math

import bus_client
from pages import sentiment as S


def _snap(date, total, **comp):
    base = {"vix_complex": 5, "put_call": 5, "breadth": 5,
            "rotation": 5, "sector_perf": 5, "credit_pulse": 5}
    base.update(comp)
    return {
        "date": date,
        "composite": {"total_score": f"{total:.2f}", "bias": "Neutral",
                      "size_modifier": "1.00x", "aggregate_confidence": 0.8},
        "component_scores": base,
        "component_confidence": {k: 0.9 for k in base},
    }


def _snaps(*scores):
    """Consecutive daily snapshots carrying the given composite totals."""
    return [_snap(f"2026-08-{i + 1:02d}", s) for i, s in enumerate(scores)]


def test_gauge_score_scales_0_10_to_0_100():
    assert S.gauge_score("7.5") == 75.0
    assert S.gauge_score(0) == 0.0
    assert S.gauge_score("bad") == 0.0


def test_gauge_figure_is_no_longer_imported():
    """The four speedometers became two rings; nothing on this page draws a
    gauge any more, so the re-export is gone (see test_rings.py / the ring
    wiring tests below)."""
    assert not hasattr(S, "gauge_figure")


# ───────────────────────── Signals column (1x4 glowing tiles) ─────────────────
def test_signal_tile_defs_carry_the_full_reference_anatomy():
    defs = S.SIGNAL_TILE_DEFS
    assert [d["key"] for d in defs] == [
        "bias", "momentum", "yesterday", "change"]
    assert [d["label"] for d in defs] == [
        "BIAS", "MOMENTUM", "YESTERDAY", "CHANGE"]
    assert [d["descriptor"] for d in defs] == [
        "MARKET DIRECTION", "3-SESSION CHANGE", "PREVIOUS CLOSE",
        "VS YESTERDAY"]
    # every tile carries its header + footer icon
    assert all(d["icon"] and d["foot_icon"] for d in defs)


def _tile_values(bias="Neutral", momentum="Flat", change="+0.10"):
    return {"modifier": "1.00x", "bias": bias, "momentum": momentum,
            "yesterday": "6.00", "change": change}


def test_word_tone_covers_the_signal_band_vocabularies():
    """BIAS and SIGNAL carry live_composite.signal_band's OWN words — the
    positioning set and the strength set — not the composite's bias field. A
    substring bull/bear test alone would paint 'Long' and 'Cautious' amber."""
    for word in ("Bullish", "Leans Bullish"):
        assert S._word_tone(word) == "pos", word
    for word in ("Bearish", "Leans Bearish"):
        assert S._word_tone(word) == "neg", word
    assert S._word_tone("Neutral") == "warn"
    # ... and the words before 2026-11-30, for a payload still in the cache.
    for word in ("Long", "Strong Bull"):
        assert S._word_tone(word) == "pos", word
    for word in ("Short", "Strong Bear"):
        assert S._word_tone(word) == "neg", word
    assert S._word_tone("Cautious") == "warn"
    # cold cache / unknown wording
    assert S._word_tone("—") == "flat" and S._word_tone("") == "flat"
    assert S._word_tone(None) == "flat"
    assert S._word_tone("Wildly Bullish") == "pos"   # substring fallback
    assert S._word_tone("Sideways") == "warn"        # unknown -> neutral tone


def test_signal_tile_rows_negative_and_neutral_tones():
    rows = {r["key"]: r for r in
            S.signal_tile_rows(_tile_values(bias="Bearish", momentum="Falling",
                                            change="-0.30"), prev_total=5.5)}
    assert rows["bias"]["tone"] == "neg"
    assert rows["momentum"]["tone"] == "neg"
    assert "signal" not in rows
    assert rows["yesterday"]["tone"] == "warn"  # mid band
    assert rows["change"]["tone"] == "neg"
    # an exactly-flat change is 'flat', not a band colour
    flat = {r["key"]: r for r in
            S.signal_tile_rows(_tile_values(change="+0.00"), 5.5)}
    assert flat["change"]["tone"] == "flat"


def test_signal_tile_rows_cold_cache_is_flat_not_invented():
    # No prior session -> YESTERDAY is flat rather than banded off a missing
    # number; em-dash bias/signal/change are unknown -> flat.
    rows = {r["key"]: r for r in
            S.signal_tile_rows(_tile_values(bias="—", momentum="—", change="—"),
                               prev_total=None)}
    assert rows["bias"]["tone"] == "flat"
    assert rows["momentum"]["tone"] == "flat"
    assert rows["yesterday"]["tone"] == "flat"
    assert rows["change"]["tone"] == "flat"


def test_render_paints_velocity_and_divergence_from_cache():
    """Smoke: a populated composite carrying velocity + divergence renders."""
    from nicegui import ui

    bus_client.reset()
    bus_client.bus().cache_set("cache:sentiment:composite", {
        "live": _snap("2026-08-14", 7.1),
        "composite_at": "2026-08-14T09:30:00",
        "proxy_up": True,
        "derived": {"weights": {"vix_complex": 0.3}, "size": "1.10x",
                    "bias": "Long", "signal": "Bullish",
                    "velocity": {"text": "3d ROC: +0.42",
                                 "flag": "REGIME BREAK: +2.30σ from 20d mean"},
                    "divergence": "breadth lagging"},
    })
    bus_client.bus().cache_set("cache:sentiment:history",
                               {"snaps": _snaps(5.0, 6.0), "spy": []})
    with ui.card():
        S.render()  # must not raise


def test_sc_text_class():
    assert S.sc_text_class(7) == S.TXT_G
    assert S.sc_text_class(3) == S.TXT_R
    assert S.sc_text_class(5) == S.TXT_Y


def test_trend_short_covers_both_vocabularies():
    for k in ("bullish", "lack_of_bullishness", "neutral",
              "lack_of_bearishness", "bearish"):
        assert k in S._TREND_SHORT
    for k in ("bull_trend", "pullback_in_bull", "range",
              "bear_rally", "bear_trend"):
        assert k in S._TREND_SHORT


# The five-state words are FLIGHT words (2026-09-10), replacing Bull / Weak Bull
# / Neutral / Resilient / Bear. Each names the direction AND whether there is
# force behind it — engine on or off — which are the two axes the classifier
# measures. "Resilient" named neither, and it showed beside a trend ring sitting
# in its bearish band. The internal keys are unchanged.
_FLIGHT_WORDS = {"bullish": "Climbing", "lack_of_bullishness": "Stalling",
                 "neutral": "Circling", "lack_of_bearishness": "Gliding",
                 "bearish": "Diving"}

# The hover text for each word: the picture behind it, then what that picture
# means for a trade where it means anything.
_FLIGHT_PICTURES = {
    "bullish": "Engine on, gaining height: buyers are pushing and price is "
               "rising.",
    "lack_of_bullishness": "Nose still up but losing lift: price is high and "
                           "the buying has run out. A stall comes before a "
                           "drop — favor call credit spreads, trim longs.",
    "neutral": "Holding pattern, waiting for clearance: buyers and sellers are "
               "balanced.",
    "lack_of_bearishness": "Coming down with the engine off: lower, but nobody "
                           "is pushing it. A glide ends on a runway — a floor "
                           "is forming, favor put credit spreads.",
    "bearish": "Nose down under power: urgent selling.",
}


def test_the_five_state_words_are_the_flight_set():
    for state, word in _FLIGHT_WORDS.items():
        assert S._TREND_SHORT[state] == word, state


def test_each_flight_word_has_its_picture():
    for state, picture in _FLIGHT_PICTURES.items():
        assert S.trend_picture(state) == picture, state


def test_a_state_with_no_flight_word_has_no_picture():
    """The 30-day structural words are a different vocabulary with no picture
    behind them; an unknown or absent state is not a reading at all."""
    for state in ("bull_trend", "range", "wat", "", None):
        assert S.trend_picture(state) == "", state


def test_market_state_evidence_rows():
    ev = ["direction 75/100", "aggression -0.37"]
    assert S.market_state_evidence_rows({"evidence": ev}) == ev
    assert S.market_state_evidence_rows({}) == []
    assert S.market_state_evidence_rows(None) == []
    assert S.market_state_evidence_rows({"evidence": None}) == []


# ── Market Trend speedometer (needle = the directional 0-100 trend score) ─────
def test_trend_gauge_value_uses_score_directly():
    assert S.trend_gauge_value({"score": 84.0}) == 84.0
    assert S.trend_gauge_value({"smoothed_score": 62.5, "score": 70}) == 62.5  # prefers smoothed
    assert S.trend_gauge_value({"score": 0.0}) == 0.0                          # 0 is valid
    assert S.trend_gauge_value(None) == 50.0
    assert S.trend_gauge_value({}) == 50.0
    assert S.trend_gauge_value({"score": 150}) == 100.0                        # clamped


def test_trend_subscore_rows():
    rows = S.trend_subscore_rows({
        "sub_scores": {"price": 88, "breadth": 80, "sector": 82, "vix": 70},
        "sub_confidence": {"price": 1.0, "breadth": 0.9, "sector": 1.0, "vix": 1.0}})
    assert len(rows) == 4
    assert {"name": "Price / MTF", "score": "88.0", "weight": "45%", "conf": "1.00"} in rows


def test_trend_subscore_rows_skips_missing_and_handles_empty():
    assert S.trend_subscore_rows(None) == []
    assert S.trend_subscore_rows({}) == []
    rows = S.trend_subscore_rows({"sub_scores": {"price": 60, "sector": 55}})  # 30d shape
    assert [r["name"] for r in rows] == ["Price / MTF", "Sector"]
    assert rows[0]["conf"] == "0.00"   # missing sub_confidence -> 0.00


def test_composite_series_filters_zeros_and_blanks():
    snaps = [_snap("2026-06-01", 6.0), _snap("2026-06-02", 0.0),
             _snap("2026-06-03", 7.0)]
    dates, scores = S.composite_series(snaps)
    assert scores == [6.0, 7.0]
    assert dates == ["2026-06-01", "2026-06-03"]


def test_page_imports_no_app_scoring():
    """Regression for the cross-app ``scoring`` collision: the page module must
    NOT carry any app ``scoring``/``live_composite``/trend_regime references —
    those now live only in the service. Importing the page (even with options'
    ``scoring`` already bound process-wide) must not need ``WEIGHTS``."""
    assert not hasattr(S, "scoring_composite")
    assert not hasattr(S, "scoring_sector")
    assert not hasattr(S, "signal_band")
    assert not hasattr(S, "trend_regime")
    assert not hasattr(S, "WEIGHTS")
    # Removed scoring-glue helpers are gone (computed in the service now).
    assert not hasattr(S, "velocity_line")
    assert not hasattr(S, "divergence_named")
    assert not hasattr(S, "commit_trend_regime")


def test_render_graceful_empty_cache():
    """render() must paint without crashing when the bus cache is empty
    (service not running / cold start) — the Tier-3 graceful-empty path.

    The webgui suite has no NiceGUI User fixture; rendering inside a slot
    context (a card) is enough to exercise the widget wiring + initial paint.
    """
    from nicegui import ui

    bus_client.reset()  # fresh empty fakeredis cache (no service writes)
    assert bus_client.read("sentiment:composite") is None  # confirm empty
    with ui.card():
        S.render()  # must not raise


# ── render() ring wiring ─────────────────────────────────────────────────────
# The builders above are pure and covered on their own; these exercise the parts
# only render() can get wrong — which element each ring's payload lands on, that
# the two rings do not share a DOM id, and that the state words the deleted trend
# gauges used to caption survive on the Trend Detail popup.
def _render_card():
    """Render the page inside a slot context and hand back the container."""
    from nicegui import ui
    with ui.card() as card:
        S.render()
    return card


def _html_svgs(card):
    """Every ``ui.html`` on the page whose content is an SVG fragment.

    The two Day/Week/Month RINGS this used to select are gone — the console
    renders those horizons as meters. What is left is the confidence dial plus
    one sparkline per regime row."""
    from nicegui import ui
    return [e for e in card.descendants()
            if isinstance(e, ui.html) and "<svg" in (e.content or "")]


def _gauge(card, key):
    """One of the console's three Desk gauges, by its DOM id prefix."""
    from pages import console_cards
    uid = f"{console_cards.GAUGE_UID}-{key}"
    found = [e for e in _html_svgs(card) if f'id="{uid}-bezel"' in e.content]
    assert len(found) == 1, f"expected one {key} gauge, found {len(found)}"
    return found[0]


def _has_needle(gauge, key):
    from pages import console_cards
    return f"url(#{console_cards.GAUGE_UID}-{key}-needle)" in gauge.content


def _gauge_tip(gauge):
    from nicegui import ui
    tips = [e.text for e in gauge.descendants() if isinstance(e, ui.tooltip)]
    assert len(tips) == 1, tips
    return tips[0]


def _label_texts(card):
    from nicegui import ui
    return [e.text for e in card.descendants() if isinstance(e, ui.label)]


def _trend_detail_texts(card):
    """Label texts inside the Trend Detail popup ONLY.

    Scoped deliberately. Asserting over the whole page cannot see this popup's
    em-dash placeholder: the four Signals tiles render "—" too, so a page-wide
    ``"—" in texts`` passes whether or not the popup was filled — verified by
    mutation, it let a gutted else-branch through. Located via the button's
    label rather than by position, so adding a popup elsewhere cannot capture
    the wrong subtree."""
    from nicegui import ui
    btns = [e for e in card.descendants()
            if isinstance(e, ui.button) and e.text == "Trend Detail"]
    assert len(btns) == 1, f"expected one Trend Detail button, found {len(btns)}"
    return [e.text for e in btns[0].descendants() if isinstance(e, ui.label)]


def _seed_cache():
    """A composite + history payload rich enough to drive both rings and the
    Trend Detail popup. Distinct values per horizon so a ring wired to the wrong
    payload (or both rings wired to the same one) fails rather than coincides."""
    bus_client.bus().cache_set("cache:sentiment:composite", {
        "live": _snap("2026-08-14", 7.2),
        "derived": {
            "trend": {"smoothed_score": 64.0, "state": "bullish",
                      "label": "Rallying", "confidence": 0.8,
                      "description": "Broad participation, buyers in control"},
            "trend_7d": {"score": 58.0, "state": "neutral"},
            "trend_30d_ago": {"score": 41.0, "state": "bull_trend"},
        },
    })
    bus_client.bus().cache_set("cache:sentiment:history",
                               {"snaps": _snaps(*([3.0] * 5))})


def test_the_three_desk_gauges_each_mount_once_and_the_old_dials_are_gone():
    """The Desk's Sentiment, Trend and Momentum gauges replaced the hero
    numbers, the meters and the regime confidence dial (2026-12-10). A shared
    DOM id is the documented SVG collision failure, so each gauge's is pinned,
    and neither the old rings nor the regime dial may come back beside them."""
    for seed in (False, True):
        bus_client.reset()
        if seed:
            _seed_cache()
        card = _render_card()
        for key in ("sentiment", "trend", "momentum"):
            _gauge(card, key)
        svgs = [e.content for e in _html_svgs(card)]
        assert not [s for s in svgs if 'id="ring-' in s], seed
        assert not [s for s in svgs if 'id="regime-dial-' in s], seed


def test_the_bias_dial_was_dropped_from_signals():
    """By request (2026-12-10): a Bias dial always points where the Sentiment
    needle points — one score, the same five bands — so Signals carries the
    Momentum dial alone and the Bias word is the Sentiment dial's own."""
    bus_client.reset()
    _seed_cache()
    card = _render_card()
    assert not [e for e in _html_svgs(card) if "-bias-bezel" in e.content]
    assert "BIAS" not in _label_texts(card)


def test_console_svgs_mount_with_sanitizing_on():
    """The dial and sparklines keep ui.html's default client-side sanitizing.
    What makes that safe is a property of the SVG, not of this page — see
    ``test_console.test_dial_emits_nothing_the_sanitizer_would_strip``."""
    bus_client.reset()
    _seed_cache()
    svgs = _html_svgs(_render_card())
    assert svgs, "expected the dial and sparklines"
    for s in svgs:
        assert s._props["sanitize"] is True


def test_render_with_an_empty_cache_shows_the_waiting_state():
    """The cold-start read: no fabricated numbers anywhere — no gauge draws a
    needle (a needle parked at an end would read as the most extreme value),
    each says it has no reading, and the regime block says it is waiting."""
    from shared import desk_gauges
    bus_client.reset()
    card = _render_card()
    for key in ("sentiment", "trend", "momentum"):
        g = _gauge(card, key)
        assert not _has_needle(g, key), key
        assert _gauge_tip(g) == desk_gauges.NO_READING, key
    assert any("Waiting for regime" in (t or "") for t in _label_texts(card))


def test_a_seeded_gauge_draws_its_needle_and_the_desks_hover():
    from shared import desk_gauges
    bus_client.reset()
    _seed_cache()
    card = _render_card()
    for key in ("sentiment", "trend"):
        g = _gauge(card, key)
        assert _has_needle(g, key), key
        assert _gauge_tip(g) != desk_gauges.NO_READING, key
    assert "Day 72 · Week 30 · Month 30" in _gauge_tip(_gauge(card, "sentiment"))


def test_the_console_trend_card_carries_the_verdict_and_guidance():
    """The meters carry numbers only — the trend's LABEL and DESCRIPTION reach
    the reader solely through the verdict block, which sits in the same
    ``if trend:`` data path the gauge writes were cut out of."""
    bus_client.reset()
    _seed_cache()
    texts = _label_texts(_render_card())
    assert "RALLYING" in texts                                # verdict headline
    assert "Broad participation, buyers in control" in texts  # guidance


def test_trend_panel_clears_and_dashes_when_no_trend_is_published():
    """The ``else:`` branch. Replacing its whole body with ``pass`` was also
    green before this test: the labels start empty, so "still empty" only means
    something once something could have written them."""
    bus_client.reset()
    bus_client.bus().cache_set(          # composite present, derived.trend absent
        "cache:sentiment:composite", {"live": _snap("2026-08-14", 7.2)})
    card = _render_card()
    # Scoped to the popup: the Signals tiles also render "—", so a page-wide
    # check here is vacuous (it let a gutted else-branch survive mutation).
    assert _trend_detail_texts(card) == ["—"]
    assert "Rallying" not in _label_texts(card)      # badge cleared, page-wide


def _repaint(card):
    """Drive the page's version-poll callback — i.e. the REPAINT path, as opposed
    to a fresh build. Located by interval so it cannot grab a reflow timer."""
    from nicegui import ui
    timers = [e for e in card.descendants()
              if isinstance(e, ui.timer) and e.interval == 2.0]
    assert len(timers) == 1, f"expected one 2s poll timer, found {len(timers)}"
    timers[0].callback()


def test_a_repaint_that_loses_the_trend_drops_the_stale_verdict():
    """REPAINT-only semantics. A fresh page never wrote these, so "still absent"
    proves nothing there — this matters solely when a repaint follows a paint
    that HAD a trend, which is reachable: ``derived.trend`` comes from a
    module-level holder in sentiment_svc and goes absent on a restart or a
    defensive compute failure. The console gets this for free by rebuilding
    wholesale, where the old badge needed explicit ``.text = ""`` clears; this
    test is what would catch a future move back to in-place updates."""
    bus_client.reset()
    _seed_cache()
    card = _render_card()
    assert "RALLYING" in _label_texts(card)        # precondition: something to go stale
    assert "Broad participation, buyers in control" in _label_texts(card)

    # Republish WITHOUT derived.trend — the version bump is what drives the poll.
    bus_client.bus().cache_set("cache:sentiment:composite",
                               {"live": _snap("2026-08-14", 7.2), "derived": {}})
    _repaint(card)

    assert "RALLYING" not in _label_texts(card)
    assert "Broad participation, buyers in control" not in _label_texts(card)
    assert _trend_detail_texts(card) == ["—"]


def test_each_card_reads_its_horizons_from_its_own_payload():
    """Distinct values per card, so a card wired to the wrong payload (or both
    wired to the same one) fails rather than coincides. The numbers the hero
    and the meters carried now sit on one line under each gauge."""
    bus_client.reset()
    _seed_cache()
    texts = _label_texts(_render_card())
    # live composite 7.20 -> 72; the five 3.00 snapshots -> 30 for week and month
    assert "Day 72 · Week 30 · Month 30" in texts
    # derived.trend.smoothed_score, trend_7d, trend_30d_ago
    assert "Day 64 · Week 58 · Month 41" in texts


def test_horizons_text_dashes_a_horizon_with_no_reading():
    from pages import console_cards as CARDS
    arcs = [{"caption": "DAY", "value": 64.4}, {"caption": "WEEK", "value": None},
            {"caption": "MONTH", "value": float("nan")}]
    assert CARDS.horizons_text(arcs) == "Day 64 · Week — · Month —"
    assert CARDS.horizons_text(None) == ""


def test_the_position_size_moved_to_the_sentiment_card():
    """It was the Bias tile's footer; the Bias tile went with the Bias dial, and
    the size is what the Bias word turns into, so it sits under that word."""
    bus_client.reset()
    bus_client.bus().cache_set("cache:sentiment:composite", {
        "live": _snap("2026-08-14", 3.6),
        "derived": {"size": "0.85x", "bias": "Leans Bearish"}})
    texts = _label_texts(_render_card())
    assert "POSITION SIZE" in texts and "0.85x" in texts
    bus_client.reset()
    _seed_cache()                     # no band published -> no size line
    assert "POSITION SIZE" not in _label_texts(_render_card())


def test_trend_detail_names_the_state_of_all_three_horizons():
    """The deleted trend gauges captioned their faces with the state word. The
    Day word survives on the regime badge, but Week/Month have no badge — so
    losing this line loses those two readings outright."""
    bus_client.reset()
    _seed_cache()
    assert ["Day Climbing · Week Circling · Month BULL"] == [
        t for t in _trend_detail_texts(_render_card()) if t.startswith("Day ")]


def test_trend_detail_dashes_a_horizon_the_service_has_not_published():
    """``trend_7d`` is not published until sentiment_svc restarts — that horizon
    must read as absent, not borrow another horizon's word."""
    bus_client.reset()
    bus_client.bus().cache_set("cache:sentiment:composite", {
        "live": _snap("2026-08-14", 7.2),
        "derived": {"trend": {"score": 64.0, "state": "bullish"}}})
    assert ["Day Climbing · Week — · Month —"] == [
        t for t in _trend_detail_texts(_render_card()) if t.startswith("Day ")]


def _label_tooltips(card):
    """``(label text, tooltip text)`` for every tooltip hung on a label, so a
    hover is checked against the word it describes, not merely found."""
    from nicegui import ui
    out = []
    for e in card.descendants():
        if isinstance(e, ui.tooltip):
            parent = e.parent_slot.parent
            if isinstance(parent, ui.label):
                out.append((parent.text, e.text))
    return out


def test_hovering_the_trend_word_describes_it():
    bus_client.reset()
    _seed_cache()
    assert ("CLIMBING", _FLIGHT_PICTURES["bullish"]) in _label_tooltips(
        _render_card())


def test_a_trend_with_no_word_carries_no_hover():
    """No pill is drawn for a state outside the vocabulary, so there is nothing
    to hover — and no picture may appear anywhere else in its place."""
    bus_client.reset()
    bus_client.bus().cache_set("cache:sentiment:composite", {
        "live": _snap("2026-08-14", 7.2),
        "derived": {"trend": {"score": 64.0, "state": "wat"}}})
    tips = [t for _w, t in _label_tooltips(_render_card())]
    assert not set(tips) & set(_FLIGHT_PICTURES.values())


# ── BIAS hover ───────────────────────────────────────────────────────────────
# The word is a band of ONE number, bias_band(total) over the 0-10 composite,
# so the hover says which band. High means calm, supportive conditions
# (sentiment-dashboard's test_scale_direction.py pins that); until 2026-09-11
# these hovers called the scale contrarian. The second band tile (SIGNAL, then
# STRENGTH) said the same five bands in other words and went on 2026-11-30.
_BIAS_WORDS = ("Bullish", "Leans Bullish", "Neutral", "Leans Bearish", "Bearish")


def test_every_bias_word_has_a_hover():
    for word in _BIAS_WORDS:
        assert S.band_word_picture("bias", word).strip(), word
    assert len({S.band_word_picture("bias", w) for w in _BIAS_WORDS}) == 5


def test_the_dropped_strength_tile_has_no_hover_table():
    assert "signal" not in S.BAND_WORD_PICTURE
    assert S.band_word_picture("signal", "Bearish") == ""


def test_the_hovers_describe_conditions_in_the_scales_real_direction():
    """High = calm and supportive, low = stress. The old hovers read the
    scale as contrarian ('Bullish means the crowd is fearful'), the opposite
    of what every scorer measures."""
    for word in _BIAS_WORDS:
        tip = S.band_word_picture("bias", word).lower()
        for banned in ("contrarian", "fear", "greed", "complacen"):
            assert banned not in tip, (word, banned)
    for word in ("Bullish", "Leans Bullish"):
        assert "calm" in S.band_word_picture("bias", word), word
    for word in ("Leans Bearish", "Bearish"):
        assert "stress" in S.band_word_picture("bias", word), word


def test_a_dash_or_an_unknown_word_has_no_hover():
    for key, word in (("bias", "—"), ("bias", ""), ("bias", None),
                      ("signal", "Wat"), ("yesterday", "6.00"),
                      ("change", "+0.10")):
        assert S.band_word_picture(key, word) == "", (key, word)


def test_signal_tile_rows_carry_each_words_hover():
    rows = {r["key"]: r for r in
            S.signal_tile_rows(_tile_values(bias="Bearish", momentum="Falling Fast"),
                               prev_total=5.5)}
    assert rows["bias"]["tip"] == S.band_word_picture("bias", "Bearish")
    assert rows["momentum"]["tip"] == S.band_word_picture("momentum",
                                                          "Falling Fast")
    assert rows["yesterday"]["tip"] == "" and rows["change"]["tip"] == ""


def test_hovering_the_bias_and_momentum_words_describes_them():
    bus_client.reset()
    bus_client.bus().cache_set("cache:sentiment:composite", {
        "live": _snap("2026-08-14", 7.2),
        "derived": {"size": "0.85x", "bias": "Leans Bearish",
                    "momentum": "Rising",
                    "trend": {"score": 64.0, "state": "bullish"}}})
    tips = _label_tooltips(_render_card())
    assert ("RISING", S.band_word_picture("momentum", "Rising")) in tips
    # The Bias word is the Sentiment card's pill: the live composite's word.
    neutral = S.band_word_picture("bias", "Neutral")
    assert any(w.startswith("NEUTRAL") and t == neutral for w, t in tips)


def test_a_dashed_tile_carries_no_hover():
    bus_client.reset()
    _seed_cache()          # no size/bias/signal published -> both tiles dash
    assert not [t for w, t in _label_tooltips(_render_card()) if w == "—"]


def test_sentiment_avg_or_none_is_none_with_no_snaps():
    assert S.sentiment_avg_or_none([], 5) is None
    assert S.sentiment_avg_or_none(None) is None


def test_sentiment_avg_drops_non_finite_scores():
    """A non-finite total_score must be DROPPED, not averaged. NaN already
    fails composite_series' ``v > 0`` filter; inf survives it, and inf would
    reach the ring as a clamped 100.0 — a confident full arc built on garbage."""
    good = _snap("2026-08-01", 6.0)
    for bad in ("nan", "inf", "-inf"):
        snaps = [good, {"date": "2026-08-02", "composite": {"total_score": bad}}]
        v = S.sentiment_avg_or_none(snaps)
        assert v == 6.0 and math.isfinite(v), bad
    # A history of NOTHING BUT garbage is no reading at all, not a 100.0 arc.
    assert S.sentiment_avg_or_none(
        [{"date": "2026-08-01", "composite": {"total_score": "inf"}}]) is None


def test_sentiment_30d_avg_is_gone():
    """Deleted with the 30-Day-Avg speedometer it fed: it was a pure alias for
    ``sentiment_avg(snaps)`` with no remaining caller."""
    assert not hasattr(S, "sentiment_30d_avg")


# ── Day/Week/Month arc builders (the two concentric rings) ───────────────────
def test_sentiment_arcs_scales_composite_to_0_100():
    live = {"composite": {"total_score": 7.2}}
    arcs = S.sentiment_arcs(live, _snaps(5.0, 5.0))
    assert [a["caption"] for a in arcs] == ["DAY", "WEEK", "MONTH"]
    assert arcs[0]["value"] == 72.0
    assert arcs[1]["value"] == 50.0


def test_sentiment_arcs_falls_back_to_the_last_snap_when_live_is_absent():
    arcs = S.sentiment_arcs(None, _snaps(4.0, 6.0))
    assert arcs[0]["value"] == 60.0


def test_sentiment_arcs_week_and_month_are_none_with_no_history():
    arcs = S.sentiment_arcs({"composite": {"total_score": 7.0}}, [])
    assert arcs[1]["value"] is None and arcs[2]["value"] is None


def test_sentiment_arcs_day_is_none_with_neither_live_nor_history():
    """Cold start: no payload at all is no reading, not a real 0 (which the
    ring would draw as a genuine maximally-bearish arc)."""
    arcs = S.sentiment_arcs(None, [])
    assert [a["value"] for a in arcs] == [None, None, None]


def test_sentiment_arcs_week_uses_the_five_session_window():
    """Mutation guard: WEEK must not silently become MONTH."""
    snaps = _snaps(*([1.0] * 15 + [9.0] * 5))
    arcs = S.sentiment_arcs(None, snaps)
    assert arcs[1]["value"] == 90.0    # last 5
    assert arcs[2]["value"] == 30.0    # all 20


def test_sentiment_arcs_clamps_a_real_reading_but_drops_a_non_finite_one():
    """A genuine out-of-band composite clamps to the ring's maximum; a
    non-finite one is NOT a reading and must not paint a full arc."""
    arcs = S.sentiment_arcs({"composite": {"total_score": 99.0}},
                            [{"composite": {"total_score": "inf"}}])
    assert arcs[0]["value"] == 100.0        # clamped real value
    assert arcs[1]["value"] is None         # inf is no reading
    assert arcs[2]["value"] is None


def test_sentiment_arcs_day_drops_a_non_finite_score_too():
    """The Day arc needs the same guard as Week/Month, and for the same reason:
    ``gauge_score`` ends in ``min(100.0, x)`` and ``min(100.0, nan)`` is 100.0,
    so a poisoned score painted a confident FULL outer arc. The test above only
    ever fed Day a real 99.0, so this was unguarded as well as unfixed."""
    for bad in ("inf", "nan", float("inf"), float("nan")):
        arcs = S.sentiment_arcs({"composite": {"total_score": bad}}, [])
        assert arcs[0]["value"] is None, bad
    # -inf clamped to 0.0 rather than 100.0 — still a fabricated reading.
    assert S.sentiment_arcs({"composite": {"total_score": "-inf"}}, [])[0]["value"] is None
    # A real reading still gets through, so this is not a blanket None.
    assert S.sentiment_arcs({"composite": {"total_score": 7.2}}, [])[0]["value"] == 72.0


def test_sentiment_arcs_day_drops_an_unparseable_score_too():
    """The MIRROR of the non-finite case, and the same contradiction one input
    to the left. ``_safe_float``'s 0.0 default painted junk as a genuine
    maximally-BEARISH full arc, so 'n/a' gave DAY 0.0 beside WEEK/MONTH None off
    a single snapshot. Day now passes ``None`` as its default, matching
    ``_trend_arc_value``, which already did."""
    for bad in ("n/a", "", [], {}):
        arcs = S.sentiment_arcs({"composite": {"total_score": bad}}, [])
        assert arcs[0]["value"] is None, bad
    assert [a["value"] for a in
            S.sentiment_arcs(None, [{"composite": {"total_score": "n/a"}}])] \
        == [None, None, None]
    # A real 0.0 is still a READING, not missing data — the distinction the
    # whole None contract exists to preserve.
    assert S.sentiment_arcs({"composite": {"total_score": 0.0}}, [])[0]["value"] == 0.0


def test_sentiment_arcs_cannot_contradict_itself_across_horizons():
    """The sharpest form of the bug, needing no ``live`` payload: ONE poisoned
    snapshot is both the Day source and the whole history, so Day read 100.0
    beside Week/Month None — a single call disagreeing with itself."""
    arcs = S.sentiment_arcs(None, [{"composite": {"total_score": "inf"}}])
    assert [a["value"] for a in arcs] == [None, None, None]


def test_trend_arcs_reads_all_three_horizons():
    derived = {"trend": {"smoothed_score": 71.0},
               "trend_7d": {"score": 61.0},
               "trend_30d_ago": {"score": 52.0}}
    arcs = S.trend_arcs(derived)
    assert [a["caption"] for a in arcs] == ["DAY", "WEEK", "MONTH"]
    assert [a["value"] for a in arcs] == [71.0, 61.0, 52.0]


def test_trend_arcs_week_is_none_before_the_service_publishes_it():
    """trend_7d is absent until sentiment_svc is restarted -> track-only."""
    arcs = S.trend_arcs({"trend": {"smoothed_score": 71.0}})
    assert arcs[1]["value"] is None


def test_trend_arcs_handles_an_empty_derived_block():
    arcs = S.trend_arcs({})
    assert all(a["value"] is None for a in arcs)
    assert len(arcs) == 3
    assert S.trend_arcs(None) == arcs


def test_trend_arcs_scoreless_horizon_is_none_not_a_fabricated_50():
    """A published-but-scoreless horizon is exactly where trend_gauge_value
    falls back to its neutral 50.0 — the ring must say "no data" instead."""
    assert S.trend_gauge_value({"state": "neutral"}) == 50.0   # the fallback
    arcs = S.trend_arcs({"trend": {"state": "neutral"}, "trend_7d": {}})
    assert arcs[0]["value"] is None
    assert arcs[1]["value"] is None


def test_trend_arcs_unparseable_score_is_none_the_second_50_fallback():
    """trend_gauge_value has TWO fallbacks: the explicit ``v is None`` and the
    implicit ``_safe_float(v, 50.0)`` for a non-None non-numeric. Both must
    read as "no data" on the ring."""
    for junk in ("n/a", "", [], {}, None):
        assert S.trend_gauge_value({"score": junk}) == 50.0        # the fallback
        assert S.trend_arcs({"trend": {"score": junk}})[0]["value"] is None, junk


def test_trend_arcs_non_finite_score_is_none_not_a_clamped_100():
    """``_clamp(nan, 0, 100)`` is 100.0 — ``min(100.0, nan)`` returns 100.0
    because the comparison is False — so an unguarded NaN paints a full,
    maximally-bullish arc. JSON round-trips Infinity/NaN, so this is reachable."""
    # The trap was trend_gauge_value(nan) == 100.0; since 2026-11-28 a NaN
    # reads as a missing score (the needle's 50), and the arc still says None.
    assert S.trend_gauge_value({"score": float("nan")}) == \
        S.trend_gauge_value({"score": None})
    for junk in (float("nan"), float("inf"), float("-inf"), "nan", "inf"):
        assert S.trend_arcs({"trend": {"score": junk}})[0]["value"] is None, junk


def test_trend_arcs_keeps_a_real_zero_and_clamps():
    arcs = S.trend_arcs({"trend": {"score": 0.0}, "trend_7d": {"score": 150}})
    assert arcs[0]["value"] == 0.0        # a real 0 is a reading, not "no data"
    assert arcs[1]["value"] == 100.0      # clamped


def test_trend_arcs_zero_confidence_is_no_data_not_a_neutral_50():
    """The failure path that actually fires in production.

    The service does NOT omit a horizon it failed to compute — ``_neutral_trend``
    and ``_neutral_structural_trend`` both return a fully shaped dict carrying
    score 50.0 / confidence 0.0, and ``compute_7d_trend`` swallows its own
    exceptions to return exactly that. So a proxy blip replaces a good reading
    with a confident-looking 50, and every absent-key guard misses it."""
    published_neutral = {"score": 50.0, "state": "range", "confidence": 0.0}
    arcs = S.trend_arcs({"trend": published_neutral,
                         "trend_7d": published_neutral,
                         "trend_30d_ago": published_neutral})
    assert [a["value"] for a in arcs] == [None, None, None]


def test_trend_arcs_a_confident_neutral_reading_still_paints():
    """The converse, and the reason this guard keys on CONFIDENCE not on the
    score: a genuine 50 backed by evidence is a real reading and must survive.
    Blanking it would trade one fabrication for a different lie."""
    arcs = S.trend_arcs({"trend": {"score": 50.0, "confidence": 0.65}})
    assert arcs[0]["value"] == 50.0


def test_trend_arcs_a_missing_confidence_key_still_paints():
    """Absent confidence must not read as zero — older payloads and the page's
    own test fixtures omit it, and they carry real scores."""
    arcs = S.trend_arcs({"trend": {"smoothed_score": 71.0}})
    assert arcs[0]["value"] == 71.0


# ── Colorized intraday figures (Task 4) ──────────────────────────────────────
_PTS = [{"ts": 1000, "sentiment": 3.0, "trend": 20.0},
        {"ts": 1120, "sentiment": 6.0, "trend": 55.0},
        {"ts": 1240, "sentiment": 8.0, "trend": 85.0}]


def test_sentiment_intraday_figure_uses_sequential_index_slots():
    # Points map to sequential integer slots (a synthetic category axis packs the
    # trading days contiguously — no overnight dead space). Each point carries its
    # value in ``y`` and its CT date+time in ``name`` (for the tooltip).
    fig = S.build_sentiment_intraday_figure(_PTS)
    data = fig["series"][0]["data"]
    assert len(data) == 3
    assert data[0]["x"] == 0 and data[0]["y"] == 3.0 and "name" in data[0]
    assert [d["x"] for d in data] == [0, 1, 2]           # contiguous slots


def test_sentiment_intraday_figure_has_value_zones():
    fig = S.build_sentiment_intraday_figure(_PTS)
    zones = fig["series"][0]["zones"]
    # red <=4.5, yellow <=6.5, green above
    assert zones[0]["value"] == 4.5 and zones[1]["value"] == 6.5
    assert "color" in zones[-1]


def test_trend_intraday_figure_rescaled_to_0_10():
    # Trend is stored 0-100 but shown on a 0-10 scale (like sentiment): value ×0.1,
    # y-axis max 10, and zone boundaries at 3/7 (the 30/70 trend-state cuts /10).
    fig = S.build_trend_intraday_figure(_PTS)
    data = fig["series"][0]["data"]
    assert data[2]["y"] == 8.5                     # 85.0 → 8.5
    zones = fig["series"][0]["zones"]
    assert zones[0]["value"] == 3 and zones[1]["value"] == 7
    assert fig["yAxis"]["min"] == 0 and fig["yAxis"]["max"] == 10


def test_intraday_figures_break_line_across_overnight_gap():
    # Two RTH points on consecutive CT days (overnight gap > threshold): a NULL slot
    # is inserted (so the line breaks — each trading day is its own segment) but the
    # days stay CONTIGUOUS on the index axis (no dead space). Two days → two labeled
    # tick positions.
    from datetime import datetime
    from zoneinfo import ZoneInfo
    CT = ZoneInfo("America/Chicago")
    ts1 = int(datetime(2025, 1, 1, 14, 0, tzinfo=CT).timestamp())   # 14:00 CT day 1
    ts2 = int(datetime(2025, 1, 2, 8, 30, tzinfo=CT).timestamp())   # 08:30 CT day 2
    pts = [{"ts": ts1, "sentiment": 5.0, "trend": 50.0},
           {"ts": ts2, "sentiment": 6.0, "trend": 60.0}]
    for fig in (S.build_sentiment_intraday_figure(pts),
                S.build_trend_intraday_figure(pts)):
        data = fig["series"][0]["data"]
        # 2 real points + 1 null slot between them, all on contiguous integer slots.
        assert len(data) == 3
        assert any(d.get("y") is None for d in data)
        assert [d["x"] for d in data] == [0, 1, 2]
        assert len(fig["xAxis"]["tickPositions"]) == 2   # one labeled tick per day
        # No datetime axis / stock-only keys (those froze updates or dropped labels).
        assert "type" not in fig["xAxis"] and "breaks" not in fig["xAxis"]
        assert "time" not in fig

    # No break when points are within the same session (small gap) → no null slot.
    close = [{"ts": ts1, "sentiment": 5.0, "trend": 50.0},
             {"ts": ts1 + 120, "sentiment": 6.0, "trend": 60.0}]
    d = S.build_sentiment_intraday_figure(close)["series"][0]["data"]
    assert len(d) == 2 and all(pt.get("y") is not None for pt in d)


def test_intraday_figures_empty_points_are_valid():
    assert S.build_sentiment_intraday_figure([])["series"][0]["data"] == []
    assert S.build_trend_intraday_figure(None)["series"][0]["data"] == []


def test_intraday_figures_render_in_central_time():
    # The recorded ts are UTC epoch; the per-point tooltip name (and the day-boundary
    # tick labels) must format in Central Time, not UTC. A ts at 12:00 UTC is 06:00
    # (CST) / 07:00 (CDT) CT — so the name's time is NOT "12:00".
    from datetime import datetime
    from zoneinfo import ZoneInfo
    ts = 1_735_732_800  # 2025-01-01 12:00:00 UTC
    ct = datetime.fromtimestamp(ts, ZoneInfo("America/Chicago"))
    fig = S.build_sentiment_intraday_figure([{"ts": ts, "sentiment": 5.0, "trend": 50.0}])
    name = fig["series"][0]["data"][0]["name"]
    assert f"{ct:%H:%M}" in name          # CT time-of-day
    assert "12:00" not in name            # NOT the UTC time-of-day


# ── the Market Regime Console on the page kit (Phases 3 & 4, Task 6) ─────────
# The page frame, the header line, the three buttons, the wait region and the
# status line. The console's CARDS — their hues, their glows, their hairline
# grids — are untouched: they are the data, and the kit takes only the chrome.


def _buttons(card):
    from nicegui import ui
    return [e for e in card.descendants() if isinstance(e, ui.button)]


def _button(card, text):
    """The button with exactly this label. Named rather than positional: the
    kit puts Refresh in the header's action row and this page holds three."""
    found = [b for b in _buttons(card) if str(b.text) == text]
    assert len(found) == 1, f"expected one {text} button, found {len(found)}"
    return found[0]


def _scrim(card):
    """The region's wait scrim — the element the kit hangs its spinner in, and
    the one that carries the shown/hidden state (``busy.build_busy`` calls
    ``set_visibility`` on the scrim, not on the spinner inside it).

    Counted rather than taken first, and scoped to THIS render.
    ``ui.context.client.elements`` is the auto-index client the whole module
    shares, so a page-wide search would hand back a spinner some earlier test's
    render left behind and the assertions below would pass whatever this page
    did. ``card.descendants()`` walks the live tree under one render only."""
    from nicegui import ui
    found = [e for e in card.descendants() if isinstance(e, ui.spinner)]
    assert len(found) == 1, f"expected the region's one spinner, found {len(found)}"
    return found[0].parent_slot.parent


def _click(button):
    """Fire a button's click handler. NiceGUI wraps an ``on_click`` in a one-arg
    lambda taking the click args, so the stored handler is not the one passed."""
    next(listener.handler for listener in button._event_listeners.values()
         if listener.type == "click")(None)


def _status_text(card):
    """The page's one status line, by the classes ``kit.status_line`` wears.

    Located by ROLE rather than by position, so moving it from the foot of the
    page to under the header (which this migration does) cannot silently pick a
    different label."""
    from nicegui import ui
    from pages.options import theme as _theme
    wanted = set(_theme.EYEBROW.split())
    found = [e.text for e in card.descendants()
             if isinstance(e, ui.label) and wanted <= set(e._classes)
             and "Proxy:" in (e.text or "")]
    assert len(found) == 1, f"expected one status line, found {found}"
    return found[0]


def test_the_console_frame_is_the_kit_and_carries_no_surface_of_its_own():
    """``stale=True`` is honest here: ``sentiment:composite`` republishes every
    120 s in session (``sentiment_svc.scheduler.REFRESH_INTERVAL_SEC``) and the
    view is in neither ``alerts.RTH_ONLY_VIEWS`` nor ``alerts.STALE_OVERRIDES``,
    so the nav badge's own 600 s / 45 min thresholds are the right ones."""
    import inspect
    src = inspect.getsource(S)
    assert "kit.page()" in src
    assert 'kit.header(screen_names.name("/sentiment"), view=VIEW, stale=True)' in src
    assert "kit.region(" in src
    # The page's own display face and its page-scoped ground are gone.
    for token in ("CONSOLE_FONT_HEAD_HTML", "CONSOLE_PAGE"):
        assert token not in src, f"{token} is a page-scoped surface value"
    # ONE view name, bound once and used by the header stamp, the cache read and
    # the version poll, so a stamp cannot end up describing a different key from
    # the one the page watches.
    assert 'VIEW = "sentiment:composite"' in src
    assert src.count('"sentiment:composite"') == 1, \
        "the composite view is still spelled inline somewhere; use VIEW"


def test_the_refresh_toast_is_gone_because_the_region_spinner_says_it():
    """A toast reports the OUTCOME of an action; waiting is what a spinner is
    for. This page's only toast said "Refreshing —", which is the spinner's own
    sentence — and the spinner it duplicated did not even exist (below)."""
    import inspect
    src = inspect.getsource(S)
    assert "ui.notify" not in src
    assert "Refreshing — the page updates" not in src


def test_the_wait_scrim_survives_the_build_repaint_that_used_to_delete_it():
    """The bug this migration fixes, and it is load-bearing on this page.

    ``build_busy`` mounted the scrim INSIDE ``console_root`` — the very
    container ``console_page.apply`` opens by clearing. ``render()`` ends by
    calling ``_apply()``, so the scrim was deleted before the page had finished
    building, and every later Refresh raised one that no longer existed.
    ``kit.region`` keeps the spinner on ``outer`` and clears only ``content``."""
    bus_client.reset()
    _seed_cache()
    card = _render_card()
    assert _scrim(card).visible is False, "the region starts at rest"


def test_refresh_raises_a_spinner_that_used_to_be_a_deleted_element():
    """The other half: the scrim has to be there when the reader asks for it."""
    bus_client.reset()
    _seed_cache()
    card = _render_card()
    _click(_button(card, "Refresh"))
    assert _scrim(card).visible is True


def test_refresh_is_a_header_action_rather_than_a_row_of_the_pages_own():
    """The page's one command action, so it belongs beside the Updated stamp.
    Read off the DOM, not the source: ``with head.actions:`` is in the source
    whichever row the button actually lands in."""
    from nicegui import ui
    bus_client.reset()
    _seed_cache()
    card = _render_card()
    actions = _button(card, "Refresh").parent_slot.parent
    titles = [e for e in card.descendants()
              if isinstance(e, ui.label) and e.text == "Sentiment"]
    assert len(titles) == 1, f"expected the kit header title, found {len(titles)}"
    assert actions.parent_slot.parent is titles[0].parent_slot.parent, \
        "Refresh is not in the kit header's action row"


def test_the_two_popup_triggers_are_quiet_kit_buttons_that_still_press_and_hold():
    """Components and Trend Detail are labelled buttons with a hold gesture, not
    page actions — so they take the kit's ``quiet`` kind and keep every one of
    their three listeners. The labels are verbatim: ``_trend_detail_texts``
    locates the popup by its button's text."""
    from pages.options import theme as _theme
    bus_client.reset()
    _seed_cache()
    card = _render_card()
    for label in ("Components", "Trend Detail"):
        btn = _button(card, label)
        for cls in _theme.BTN_QUIET.split():
            assert cls in btn._classes, f"{label}: not a quiet kit button ({cls})"
        types = {listener.type for listener in btn._event_listeners.values()}
        assert {"mousedown", "mouseup", "mouseleave"} <= types, \
            f"{label}: lost its press-and-hold wiring"


def test_the_status_line_drops_the_clock_the_header_stamp_owns():
    """Rule 4: the page's own freshness lives in the header stamp and nowhere
    else. What stays is what a stamp cannot say — which session the market is
    in, when the next read is due, a second feed's provenance, and the proxy."""
    bus_client.reset()
    bus_client.bus().cache_set("cache:sentiment:composite", {
        "live": _snap("2026-08-14", 7.2),
        "composite_at": "2026-08-14T14:30:00+00:00", "proxy_up": True})
    bus_client.bus().cache_set("cache:sentiment:sectors", {
        "sector": {}, "sector_at": "2026-08-14T14:00:00+00:00"})
    text = _status_text(_render_card())
    assert "Updated" not in text, "the header stamp owns this page's freshness"
    assert "Next ~" in text and "Sectors " in text and "Proxy: connected" in text
    # The session word the stamp cannot carry — RTH vs EXT vs CLOSED.
    assert "US EQUITIES" in text


def test_the_status_clocks_are_central_and_say_so():
    """``_fmt_time`` rendered naive MACHINE-LOCAL time with no zone label — right
    on the Central prod box by accident, wrong anywhere else, and unreadable
    either way. Every clock in this app is Central and names itself."""
    # 14:30 UTC on an August day is 09:30 CDT.
    assert S._ct_clock("2026-08-14T14:30:00+00:00") == "09:30"
    assert S._ct_clock("2026-08-14T14:30:00+00:00", "%H:%M:%S") == "09:30:00"
    assert S._ct_clock(None) == "" and S._ct_clock("nonsense") == ""
    bus_client.reset()
    bus_client.bus().cache_set("cache:sentiment:composite", {
        "live": _snap("2026-08-14", 7.2),
        "composite_at": "2026-08-14T14:30:00+00:00", "proxy_up": True})
    text = _status_text(_render_card())
    assert "Next ~09:32 CT" in text, text


def test_the_console_header_chrome_is_gone_from_the_console_module():
    """``console_page._header`` is the half of this migration that is not in
    ``sentiment.py``: the console drew its own title, eyebrow, pulsing dot and
    SESSION / DATA AS OF chips, all of which the kit header now carries."""
    import inspect
    from pages import console_page
    assert not hasattr(console_page, "_header")
    assert not hasattr(console_page, "_chip")
    # A second freshness RULE in the tree is the thing to avoid, not merely an
    # unused function: ``as_of_parts``'s 420 s threshold and the nav badge's
    # ``alerts.stale_after`` would age the same view differently.
    assert not hasattr(console_page, "as_of_parts")
    assert not hasattr(console_page, "STALE_AFTER_SEC")
    assert "CONSOLE_PAGE" not in console_page.SHELL
    src = inspect.getsource(console_page)
    assert "con-pulse" not in src, "the pulsing dot went with the header"
    bus_client.reset()
    _seed_cache()
    texts = _label_texts(_render_card())
    assert "MARKET REGIME CONSOLE" not in texts
    assert "SENTIMENT · TREND · SIGNALS · REGIME SHARE" not in texts


def test_the_pulse_keyframes_leave_this_page_but_stay_in_the_theme():
    """``CONSOLE_KEYFRAMES_CSS`` animates the header dot, which is gone — so the
    page stops injecting it. The CONSTANT stays: ``desk.py`` injects the same
    block for its own ``con-pulse`` dots, and Task 9 decides its fate there."""
    import inspect
    import pathlib
    from pages.options import theme as _theme
    assert "CONSOLE_KEYFRAMES_CSS" not in inspect.getsource(S)
    assert ".con-pulse" in _theme.CONSOLE_KEYFRAMES_CSS
    desk = (pathlib.Path(__file__).resolve().parents[1]
            / "pages" / "desk.py").read_text(encoding="utf-8")
    assert "ui.add_css(CONSOLE_KEYFRAMES_CSS)" in desk
    assert "con-pulse" in desk


def test_session_label_still_names_all_three_states():
    """A must-not-change guard — it passes before and after by design.

    ``session_label`` says the one thing the Updated stamp cannot: which session
    the market is in. It moves from a header chip to the status line and its
    wording is untouched, so this pins the words rather than the placement. It
    is also the first test this function has ever had."""
    import datetime as dt
    from zoneinfo import ZoneInfo
    from pages import console_page
    ct = ZoneInfo("America/Chicago")
    # Dates AFTER ``[activation] extended_hours_from`` (2026-08-17), or every
    # ETH branch is inert and the EXT case would read CLOSED for a reason that
    # has nothing to do with this page.
    assert console_page.session_label(
        dt.datetime(2026, 8, 20, 10, 0, tzinfo=ct)) == "US EQUITIES · RTH"
    assert console_page.session_label(          # GTH, 07:00 CT
        dt.datetime(2026, 8, 20, 7, 0, tzinfo=ct)) == "US EQUITIES · EXT"
    assert console_page.session_label(          # a Saturday
        dt.datetime(2026, 8, 22, 10, 0, tzinfo=ct)) == "US EQUITIES · CLOSED"


def test_the_value_palette_and_the_console_data_hues_are_untouched():
    """Charts keep their data colours: the half the kit may not reach. Passes
    before and after by design — it is the guard on what must NOT change."""
    from pages.options import theme as _theme
    charts = _theme.THEME["charts"]
    assert (S.CLR_GREEN, S.CLR_RED, S.CLR_YELLOW) == (
        charts["green"], charts["red"], charts["yellow"])
    assert S.traffic_color(7.0) == S.CLR_GREEN
    assert S.traffic_color(4.0) == S.CLR_RED
    assert S.traffic_color(5.5) == S.CLR_YELLOW
    assert S.sc_text_class(7) == S.TXT_G and S.sc_text_class(3) == S.TXT_R
    # The console's own data vocabulary, which Task 10 keeps when the surface
    # tokens retire.
    for name in ("CON_POS", "CON_NEG", "CON_WARN"):
        assert getattr(_theme, name), name
    assert set(_theme.console_colors(_theme.THEME)["regimes"]) == {
        "mean_reversion", "trending", "breakout", "choppy", "crisis"}


def _luma(hexv):
    """Relative brightness of a #rrggbb, for asserting that two text steps
    really are one step apart in the direction claimed."""
    h = hexv.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def test_the_console_footer_keeps_its_two_steps_in_the_right_order():
    """THE ONE PLACE THE LADDER DOES NOT COLLAPSE THE WAY THE PAGES DID.

    ``/desk``, ``/symbol`` and this page mapped the console's ``dim`` step onto
    the app's faintest (``palette.icon``) and its ``faint`` step onto ``MUTED``,
    which is BRIGHTER — harmless where the two never meet. The footer is where
    they meet: the regime summary was ``dim`` and the disclaimer ``faint``, two
    steps apart on purpose, and taking the mapping literally would have made
    the boilerplate out-read the reading. So the pair keeps its direction."""
    import inspect
    from pages import console as K
    from pages import console_page
    from pages.options import theme as _theme
    src = inspect.getsource(console_page._footer)
    assert "{K.MUTED}" in src, "the summary is the brighter of the two"
    assert "{K.DIM}" in src, "the disclaimer is the quieter of the two"
    assert src.index("{K.MUTED}") < src.index("{K.DIM}")
    # And it IS a real two-step pair: the app's muted step is lighter than its
    # icon step, which is what makes the order above mean something.
    P = _theme.THEME["palette"]
    assert _luma(P["muted"]) > _luma(P["icon"])
    # The rule above them is the app's one-step-brighter border, not the
    # console's accent-tinted one.
    assert "{K.RULE_STRONG}" in src and K.RULE_STRONG


def test_the_console_modules_carry_no_page_scoped_surface_token():
    """The four SHARED modules the console is built from — no page task touched
    them, because ``console_cards`` and ``console_regime`` are drawn by BOTH
    ``/sentiment`` and ``/desk``, so migrating either inside a page's task
    would have silently restyled the other."""
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[1] / "pages"
    retired = ("CONSOLE_PAGE", "CONSOLE_CARD", "CONSOLE_CELL",
               "CONSOLE_HAIRLINE", "CONSOLE_TRACK", "CONSOLE_RULE",
               "CONSOLE_DIVIDER", "CONSOLE_DISPLAY", "CON_TXT")
    for name in ("console.py", "console_cards.py", "console_regime.py",
                 "console_page.py", "console_dial.py"):
        src = (root / name).read_text(encoding="utf-8")
        body = "\n".join(l for l in src.splitlines()
                         if not l.lstrip().startswith("#"))
        for token in retired:
            assert token not in body, f"{token} still lives in {name}"


# --- AC-60: a composite with no total draws a dash, never 0.00 ----------------

def test_total_text_is_a_dash_without_a_reading():
    assert S.total_text({"total_score": None}) == "—"
    assert S.total_text({}) == "—"
    assert S.total_text({"total_score": "n/a"}) == "—"
    assert S.total_text({"total_score": float("nan")}) == "—"


def test_total_text_formats_a_real_reading():
    assert S.total_text({"total_score": "6.30"}) == "6.30"
    assert S.total_text({"total_score": 4.456}) == "4.46"


def test_tiles_show_no_change_when_today_has_no_total():
    """It printed ``0 - yesterday``: a dead feed after a 6.20 session read
    "-6.20" in the Change tile."""
    t = S.tiles({"composite": {"total_score": None}}, 6.2)
    assert t["change"] == "—"
    assert t["yesterday"] == "6.20"


# --- AC-48: "yesterday" is the service's like-for-like figure when it sends one --

def test_previous_total_prefers_the_services_figure():
    snaps = [{"date": "d", "composite": {"total_score": "3.00"}}]
    assert S.previous_total({"prev_total": 6.1}, {"composite": {}}, snaps) == 6.1


def test_previous_total_of_none_from_the_service_is_none_not_the_backfill():
    """The service says there is no like-for-like prior session. Falling back
    to the stored history here is the comparison the service just declined."""
    snaps = [{"date": "d", "composite": {"total_score": "3.00"}}]
    assert S.previous_total({"prev_total": None}, {"composite": {}}, snaps) is None


def test_previous_total_without_the_key_is_the_old_derivation():
    snaps = [{"date": "a", "composite": {"total_score": "3.00"}},
             {"date": "b", "composite": {"total_score": "4.00"}}]
    assert S.previous_total({}, {"composite": {}}, snaps) == 4.0     # live shown
    assert S.previous_total({}, None, snaps) == 3.0                  # backfill shown
