"""Flow Alerts page — pure builders. Tier-1 reader of cache:options:flow_alerts."""
import datetime as dt
from zoneinfo import ZoneInfo

from pages.options import flow
from pages.options.theme import FILL_NEG, FILL_POS, TXT_NEG, TXT_POS

CT = ZoneInfo("America/Chicago")

_XO = {"type": "crossover", "side": "calls_over", "symbol": "SPY", "ts": 1754750000,
       "call_prem": 1200000.0, "put_prem": 400000.0,
       "id": "SPY|crossover|calls_over|1754750000", "text": "SPY — call premium overtook puts"}
_UOA = {"type": "uoa", "side": "call", "symbol": "QQQ", "strike": 737.0,
        "expiry": "2026-08-09", "dte": 0, "cost": 1.72, "volume": 12400, "oi": 1100,
        "vol_oi": 11.27, "premium": 2132800.0, "ts": 1754750100,
        "id": "QQQ|uoa|call|737|2026-08-09", "text": "QQQ 0DTE 737C — UNUSUAL"}
_GF = {"type": "gamma_flip", "side": "to_negative", "symbol": "$SPX", "spot": 6412.0,
       "flip": 6400.0, "ts": 1754750400,
       "id": "$SPX|gamma_flip|to_negative|1754750400", "text": "$SPX — gamma flipped NEGATIVE"}
_VIEW = {"date": "2026-08-09", "alerts": [_XO, _UOA, _GF]}
# Kept OUT of _VIEW deliberately -- several tests above hardcode _VIEW's exact
# symbol/count/order, and folding a 4th alert type in would force unrelated
# edits across all of them for no benefit (big_delta gets its own tests below).
_BD = {"type": "big_delta", "side": "call", "symbol": "SPY", "strike": 100.0,
       "expiry": "2026-08-14", "dte": 3, "delta": 0.5, "volume": 5000,
       "delta_notional": 312_000_000.0, "pct_of_gross": 0.24, "ts": 1754750500,
       "id": "SPY|big_delta|call|100|2026-08-14", "text": "SPY big Δ: $312.00M"}


# ── rows, labels, detail ─────────────────────────────────────────────────────
def test_alert_rows_are_newest_first():
    """The service appends oldest-first; a tape reads newest-first."""
    rows = flow.alert_rows(_VIEW)
    assert [r["symbol"] for r in rows] == ["$SPX", "QQQ", "SPY"]


def test_alert_rows_survive_malformed_input():
    """render() does no validation, so the builder must be total."""
    assert flow.alert_rows(None) == []
    assert flow.alert_rows({}) == []
    assert flow.alert_rows({"alerts": "nope"}) == []
    # Non-dict entries are skipped; a bare/partial dict degrades but never raises.
    assert len(flow.alert_rows({"alerts": [None, {}, {"type": "uoa"}]})) == 2


def test_alert_rows_stamp_the_raw_kind_key_for_filtering():
    """Filters work off the raw type key, not the display label."""
    assert {r["_kind_key"] for r in flow.alert_rows(_VIEW)} == {
        "crossover", "uoa", "gamma_flip"}


def test_alert_rows_tolerate_a_uoa_alert_with_no_timestamp():
    """UOA alerts published BEFORE the service fix carry no ts — they must still
    render, just without a time."""
    stale = {k: v for k, v in _UOA.items() if k != "ts"}
    row = flow.alert_rows({"alerts": [stale]})[0]
    assert row["ts"] is None and row["time"] == "" and row["symbol"] == "QQQ"


def test_alert_rows_give_every_row_a_key_even_without_an_id():
    """row_key='id' — a duplicate/missing key would collapse rows in the table."""
    rows = flow.alert_rows({"alerts": [{"symbol": "SPY"}, {"symbol": "SPY"}]})
    assert len({r["id"] for r in rows}) == 2


def test_alert_rows_carry_the_contract_the_desk_speaks_aloud():
    """``strike``/``expiry``/``dte`` ride the SAME row the table already builds.

    The Desk's spoken alert names the contract, and the alternative to carrying
    it here was a second reader of the raw payload living in ``desk.py`` — two
    readers of one payload is precisely how this app's documented sectors-vs-
    rotation split happened. Additive: the table declares no column for them.
    """
    row = flow.alert_rows({"alerts": [_UOA]})[0]
    assert (row["strike"], row["expiry"], row["dte"]) == (737.0, "2026-08-09", 0)
    bd = flow.alert_rows({"alerts": [_BD]})[0]
    assert (bd["strike"], bd["expiry"], bd["dte"]) == (100.0, "2026-08-14", 3)


def test_alert_rows_leave_the_contract_empty_where_the_alert_has_none():
    """A crossover is a symbol-level fact and a gamma flip a book-level one.

    ``None`` and not ``0``: a zero strike would be spoken as a real contract,
    and a ``dte`` of 0 specifically means 0DTE — the one value that must never
    be manufactured out of an absence.
    """
    for a in (_XO, _GF):
        row = flow.alert_rows({"alerts": [a]})[0]
        assert row["strike"] is None
        assert row["expiry"] is None
        assert row["dte"] is None


def test_kind_labels_are_whole_words():
    """UI labels spell things out; 'UOA' means nothing at a glance.

    The four labels themselves are asserted by
    ``test_alert_kinds_say_what_happened_not_which_detector_fired``; what is
    unique here is that a row REACHES one, and that an unknown type still names
    itself rather than rendering blank."""
    for a in (_XO, _UOA, _GF):
        assert flow.alert_kind_label(a) == flow._model.TYPE_LABEL[a["type"]]
        assert " " in flow.alert_kind_label(a) or len(
            flow.alert_kind_label(a)) > 4
    assert flow.alert_kind_label({}) == "Flow"


def test_side_labels_read_directionally():
    """The words are pinned by the two vocabulary tests below; this one holds
    the wiring and the EMPTY fallback — a side the map does not know renders as
    nothing, never as a made-up direction."""
    assert flow.side_label(_XO) == "Calls over"
    assert flow.side_label(_UOA) == "Call"
    assert flow.side_label(_GF) == "Now amplifying"
    assert flow.side_label({}) == ""


def test_detail_cells_are_type_specific():
    assert flow.alert_detail(_XO) == "$1.20M calls vs $400.00K puts"
    assert flow.alert_detail(_UOA) == "0DTE 737.00C · 12,400 vol / 1,100 OI (11.27×) · $2.13M"
    assert flow.alert_detail(_GF) == "spot 6,412.00 vs flip 6,400.00"


def test_detail_is_total_over_missing_fields():
    assert flow.alert_detail({"type": "uoa"}) == ""
    assert flow.alert_detail({"type": "crossover"}) == ""
    assert flow.alert_detail({"type": "gamma_flip"}) == ""
    assert flow.alert_detail({"type": "big_delta"}) == ""
    assert flow.alert_detail(None) == ""
    assert flow.alert_detail({"type": "who_knows"}) == ""


def test_detail_dated_expiry_when_not_zero_dte():
    a = dict(_UOA, dte=2, expiry="2026-08-11", side="put")
    assert flow.alert_detail(a).startswith("2026-08-11 737.00P · ")


def test_tone_class_maps_direction_to_a_fixed_palette_class():
    """Tailwind-first: a finite (type, side) set maps to static classes, never a
    computed color or an inline style."""
    assert flow.tone_class(_XO) == TXT_POS
    assert flow.tone_class(_GF) == TXT_NEG
    assert flow.tone_class({}) == flow._TONE_NEUTRAL
    assert flow.tone_class(None) == flow._TONE_NEUTRAL


# ── Task 6: big_delta on the Flow Alerts screen ──────────────────────────────
def test_big_delta_has_a_label_of_its_own():
    """It shows a real word, not the 'Flow' fallback that untyped rows get."""
    assert "big_delta" in flow._model.TYPE_LABEL
    assert flow.alert_kind_label(_BD) not in ("", "Flow")


def test_tone_class_big_delta_is_a_distinct_hue():
    """big_delta isn't bullish/bearish call-vs-put like UOA/crossover -- it gets
    its own hue, distinct from both the pos/neg palette and the neutral fallback."""
    call_cls = flow.tone_class(_BD)
    put_cls = flow.tone_class({**_BD, "side": "put"})
    assert call_cls != flow._TONE_NEUTRAL and put_cls != flow._TONE_NEUTRAL
    assert call_cls != put_cls
    assert TXT_POS not in call_cls and TXT_NEG not in call_cls
    assert TXT_POS not in put_cls and TXT_NEG not in put_cls


def test_detail_big_delta_shows_notional_and_pct_of_gross():
    d = flow.alert_detail(_BD)
    assert "of gross" in d and "24.00%" in d
    assert "100.00C" in d


def test_alert_rows_build_end_to_end_for_big_delta():
    row = flow.alert_rows({"alerts": [_BD]})[0]
    assert row["_kind_key"] == "big_delta"
    assert row["symbol"] == "SPY"
    assert "of gross" in row["detail"]
    assert row["_tone_class"] != flow._TONE_NEUTRAL


# ── time + age ───────────────────────────────────────────────────────────────
def test_fmt_time_renders_central_clock():
    """Trading times are Central everywhere in this app; ts is unix seconds."""
    ts = dt.datetime(2026, 8, 9, 9, 32, 5, tzinfo=CT).timestamp()
    assert flow.fmt_time(ts) == "09:32:05"
    assert flow.fmt_time(None) == ""
    assert flow.fmt_time("nope") == ""


# ── table + handoff ──────────────────────────────────────────────────────────


def test_gamma_handoff_is_one_shot():
    """A stashed symbol must be consumed exactly once, or navigating back to
    Dealer Positioning later would silently re-hijack the dropdown."""
    from pages.options import handoff
    handoff.set_pending_gamma("QQQ")
    assert handoff.take_pending_gamma() == "QQQ"
    assert handoff.take_pending_gamma() is None


# ── big_delta Share column ───────────────────────────────────────────────────
def test_share_pct_is_numeric_for_big_delta_only():
    assert flow._share_pct(_BD) == 24.0                                  # 0.24 -> 24.0
    assert flow._share_pct(_UOA) is None                                 # other types
    assert flow._share_pct({"type": "big_delta"}) is None               # missing share
    assert flow._share_pct({"type": "big_delta", "pct_of_gross": None}) is None
    assert flow._share_pct(None) is None


def test_alert_rows_stamp_share_for_big_delta():
    """Share is stamped numeric for big_delta (so the column sorts by conviction)
    and left None for the other types (renders blank / sorts to one end)."""
    rows = {r["symbol"]: r for r in flow.alert_rows({"date": "d", "alerts": [_UOA, _BD]})}
    assert rows["SPY"]["share_pct"] == 24.0
    assert rows["QQQ"]["share_pct"] is None


# ── the alert vocabulary names the EVENT, not the detector ───────────────────
def test_alert_kinds_say_what_happened_not_which_detector_fired():
    """"Big delta · Call" tells a reader which of the four things options_svc
    runs produced the row. It does not tell them what the market did, which is
    the only reason the row is on screen."""
    assert flow.alert_kind_label({"type": "crossover"}) == "Premium shift"
    assert flow.alert_kind_label({"type": "uoa"}) == "Unusual volume"
    # A NOUN phrase, not "Hedging flipped": voice speaks a contract-less alert
    # as "<kind> alert", and a gamma flip always takes that path.
    assert flow.alert_kind_label({"type": "gamma_flip"}) == "Hedging flip"
    assert flow.alert_kind_label({"type": "big_delta"}) == "Outsized bet"


# ── HIRO (the hedging-flow model) on the Flow Alerts screen ─────────────────
_HS = {"type": "hiro_surge", "side": "dealers_buying", "symbol": "$SPX", "ts": 1,
       "spot": 5712.5, "impact": 2.4e9, "mult": 3.6, "window_min": 15,
       "unclassified_share": 0.18, "id": "x1", "text": "t"}
_HF = {"type": "hiro_flip", "side": "to_selling", "symbol": "SPY", "ts": 1,
       "spot": 571.2, "cum": -3.1e8, "id": "x2", "text": "t"}


def test_hiro_labels_and_tones():
    assert flow.alert_kind_label(_HS) == "Hedging surge"
    assert flow.alert_kind_label(_HF) == "Hedging reversal"
    assert flow.side_label(_HS) == "Dealers buying"
    assert flow.side_label(_HF) == "Now selling"
    assert flow.tone_class(_HS) == TXT_POS
    assert flow.tone_class(_HF) == TXT_NEG


def test_hiro_the_other_two_sides_label_and_tone_the_other_way():
    assert flow.side_label({**_HS, "side": "dealers_selling"}) == "Dealers selling"
    assert flow.side_label({**_HF, "side": "to_buying"}) == "Now buying"
    assert flow.tone_class({**_HS, "side": "dealers_selling"}) == TXT_NEG
    assert flow.tone_class({**_HF, "side": "to_buying"}) == TXT_POS


def test_hiro_detail_cells():
    assert flow.alert_detail(_HS) == \
        "≈$2.40B in 15 min · 3.60× normal · 18.00% unlabelled · model"
    assert flow.alert_detail(_HF) == "running total ≈ -$310.00M · spot 571.20 · model"
    assert flow.alert_detail({"type": "hiro_surge"}) == ""
    assert flow.alert_detail({"type": "hiro_flip"}) == ""


def test_hiro_detail_says_model_on_every_surface():
    """The Desk flow panel and the Symbol page draw ``detail`` and not the
    alert text, so the "it is a model" qualifier has to live in the detail."""
    assert flow.alert_detail(_HS).endswith(" · model")
    assert flow.alert_detail(_HF).endswith(" · model")
    assert flow.alert_detail({**_HF, "cum": 2.0e8}) == \
        "running total ≈$200.00M · spot 571.20 · model"


def test_hiro_detail_never_prints_an_invented_zero():
    """A missing reading drops its clause; it never renders as 0% / spot 0."""
    no_share = {k: v for k, v in _HS.items() if k != "unclassified_share"}
    assert flow.alert_detail(no_share) == "≈$2.40B in 15 min · 3.60× normal · model"
    assert "0%" not in flow.alert_detail({**_HS, "unclassified_share": None})
    assert flow.alert_detail({**_HF, "spot": None}) == \
        "running total ≈ -$310.00M · model"


def test_hiro_detail_treats_non_finite_numbers_as_missing():
    nan, inf = float("nan"), float("inf")
    assert flow.alert_detail({**_HS, "impact": nan}) == ""
    assert flow.alert_detail({**_HS, "unclassified_share": nan}) == \
        "≈$2.40B in 15 min · 3.60× normal · model"
    assert flow.alert_detail({**_HF, "cum": inf}) == ""
    assert flow.alert_detail({**_HF, "spot": nan}) == \
        "running total ≈ -$310.00M · model"
    assert flow.alert_detail({**_HS, "impact": True}) == ""      # a bool is no reading


def test_hiro_money_signs_and_scales():
    assert flow._hiro_money(2.4e9) == "$2.40B"
    assert flow._hiro_money(-3.1e8) == "-$310.00M"
    assert flow._hiro_money(-4_000) == "-$4.00K"
    assert flow._hiro_money(None) == ""
    assert flow._hiro_money(float("nan")) == ""


def test_hiro_money_never_prints_minus_zero():
    """A value that rounds to zero carries no sign: "-$0.00" reads as a
    direction. At two places that is anything under half a cent."""
    assert flow._hiro_money(-0.004) == "$0.00"
    assert flow._hiro_money(-0.0) == "$0.00"
    assert flow._hiro_money(0.003) == "$0.00"
    assert flow._hiro_money(-0.4) == "-$0.40"
    assert flow._hiro_money(-0.6) == "-$0.60"


def test_alert_rows_build_end_to_end_for_hiro():
    rows = {r["_kind_key"]: r for r in flow.alert_rows({"alerts": [_HS, _HF]})}
    hs, hf = rows["hiro_surge"], rows["hiro_flip"]
    assert hs["symbol"] == "$SPX" and hs["kind"] == "Hedging surge"
    assert hs["detail"].startswith("≈$2.40B in 15 min")
    assert hs["_tone_class"] == flow._TONE_POS
    assert hf["symbol"] == "SPY" and hf["kind"] == "Hedging reversal"
    assert hf["detail"].startswith("running total ≈ -$310.00M")
    assert hf["_tone_class"] == flow._TONE_NEG
    # A model of the stock hedge, not a contract: nothing to speak as a contract.
    assert hs["strike"] is None and hs["dte"] is None and hs["share_pct"] is None


# ── the service's quiet/public flags ─────────────────────────────────────────
def _public(monkeypatch, on):
    import shell
    monkeypatch.setattr(shell, "is_public", lambda: on)


def test_rows_carry_the_quiet_flag_only_when_it_is_really_true():
    rows = {r["id"]: r for r in flow.alert_rows({"alerts": [
        {**_HS, "id": "q", "quiet": True}, {**_HS, "id": "l", "quiet": False},
        {**_HS, "id": "s", "quiet": "true"}, _XO]})}
    assert rows["q"]["quiet"] is True
    assert rows["l"]["quiet"] is False
    assert rows["s"]["quiet"] is False           # only a real True silences
    assert rows[_XO["id"]]["quiet"] is False     # no key: speaks as before


def test_public_screens_hide_an_alert_marked_not_public(monkeypatch):
    _public(monkeypatch, True)
    view = {"alerts": [{**_HS, "id": "hidden", "public": False},
                       {**_HF, "id": "shown", "public": True}, _XO]}
    assert {r["id"] for r in flow.alert_rows(view)} == {"shown", _XO["id"]}


def test_the_private_app_shows_every_alert(monkeypatch):
    _public(monkeypatch, False)
    view = {"alerts": [{**_HS, "id": "hidden", "public": False}, _XO]}
    assert {r["id"] for r in flow.alert_rows(view)} == {"hidden", _XO["id"]}


def test_the_gamma_sides_moved_with_their_kind():
    """"Hedging flipped · To positive" would be LESS legible than the name it
    replaced: "to positive" is only interpretable once you know the subject is
    gamma sign, and that is exactly the word the new kind name removes."""
    assert flow.side_label({"side": "to_positive"}) == "Now damping"
    assert flow.side_label({"side": "to_negative"}) == "Now amplifying"


def test_the_call_put_sides_are_untouched():
    """The "call or put, never bought or sold" caveat this page owes its reader
    depends on these staying exactly that literal — Schwab publishes no
    time-and-sales tape, so nobody here knows who initiated."""
    assert flow.side_label({"side": "calls_over"}) == "Calls over"
    assert flow.side_label({"side": "puts_over"}) == "Puts over"
    assert flow.side_label({"side": "call"}) == "Call"
    assert flow.side_label({"side": "put"}) == "Put"


def test_the_raw_payload_keys_are_NOT_renamed():
    """The keys are the options_svc contract, the config/flow_alerts.toml
    section names and _TONE's own keys. Renaming a WORD is this page's business;
    renaming a KEY would be a cross-tier migration for no reader's benefit."""
    assert set(flow._model.TYPE_LABEL) == {"crossover", "uoa", "gamma_flip",
                                     "big_delta", "hiro_surge", "hiro_flip"}
    assert {t for t, _s in flow._TONE} == set(flow._model.TYPE_LABEL)


# ── the status line ──────────────────────────────────────────────────────────


def test_the_flow_help_calls_the_alerts_what_the_screen_calls_them():
    """Present-and-absent, because ``term in text`` alone cannot catch a rename
    that reached the screen and stopped at the hover guide."""
    import page_help
    text = page_help.HELP_MD["/options/flow"]
    for label in flow._model.TYPE_LABEL.values():
        assert f"**{label}**" in text, label
    for gone in ("**Crossover**", "**Unusual activity**", "**Gamma flip**",
                 "**Big delta**", "the **Share** column"):
        assert gone not in text, gone


# ── the Alert type chips, and remembering them ──────────────────────────────


def test_the_hidden_kinds_setting_defaults_to_nothing_hidden():
    import app_settings
    assert app_settings.DEFAULTS[flow.HIDDEN_KINDS_KEY] == []


# ── bought / sold (estimate) ─────────────────────────────────────────────────
# docs/plans/2026-10-04-flow-alert-sides-design.md
import math  # noqa: E402

import pytest  # noqa: E402

_POLL = {"bought": 620.0, "sold": 300.0, "unlabelled": 80.0}
_STREAM = {"bought": 710.0, "sold": 200.0, "unlabelled": 90.0}


def _sides(contracts, date=_VIEW["date"], public=True):
    return {"date": date, "public": public, "contracts": contracts}


def test_shares_from_a_tally():
    assert flow.shares(_POLL) == {"bought": 0.62, "sold": 0.30,
                                  "unlabelled": 0.08, "volume": 1000.0}


@pytest.mark.parametrize("bad", [
    None, {}, 5, {"bought": 1}, {"bought": 1, "sold": 1},
    {"bought": math.nan, "sold": 1, "unlabelled": 1},
    {"bought": -1, "sold": 1, "unlabelled": 1},
    {"bought": 0, "sold": 0, "unlabelled": 0},
    {"bought": True, "sold": 300, "unlabelled": 80},
    {"bought": "n/a", "sold": 300, "unlabelled": 80},
])
def test_shares_of_an_unusable_tally_is_none(bad):
    assert flow.shares(bad) is None


def test_alert_rows_carry_the_estimate_for_a_contract_alert():
    rows = {r["id"]: r for r in flow.alert_rows(
        _VIEW, _sides({_UOA["id"]: {"poll": _POLL, "stream": None, "volume": 1000.0}}))}
    assert rows[_UOA["id"]]["sides"] == "≈ bought 62.00% · sold 30.00% · unknown 8.00%"
    assert rows[_XO["id"]]["sides"] == ""        # no contract, no estimate
    assert rows[_GF["id"]]["sides"] == ""


def test_sides_parts_of_nothing_is_two_empty_strings():
    assert flow.sides_parts(None) == ("", "")
    assert flow.sides_parts({"poll": None, "stream": _STREAM}) \
        == ("", "since the alert: bought 71.00% · sold 20.00% · unknown 9.00% of 1,000")


# ── the bought / sold bar ────────────────────────────────────────────────────
def _bar_texts(bar):
    return [(s["key"], s["text"]) for s in bar["segs"]]


def test_the_bar_prints_word_and_figure_where_the_segment_is_wide_enough():
    bar = flow.sides_bar(flow.shares(
        {"bought": 4792, "sold": 3431, "unlabelled": 1777}))
    assert _bar_texts(bar) == [("bought", "Buy 47.92%"), ("sold", "Sell 34.31%"),
                               ("unlabelled", "17.77%")]
    assert bar["beside"] == ""


def test_a_sliver_prints_its_figure_beside_the_bar_never_nowhere():
    # The unknown share is always printed: a reading must never look better
    # measured than it was. Too narrow for text inside, it moves beside.
    bar = flow.sides_bar(flow.shares(_POLL))
    assert _bar_texts(bar) == [("bought", "Buy 62.00%"), ("sold", "Sell 30.00%"),
                               ("unlabelled", "")]
    assert bar["beside"] == "Unknown 8.00%"
    lopsided = flow.sides_bar(flow.shares(
        {"bought": 9120, "sold": 630, "unlabelled": 250}))
    assert lopsided["beside"] == "Sell 6.30% · Unknown 2.50%"


def test_every_share_that_traded_is_printed_inside_or_beside():
    for tally in (_POLL, _STREAM, {"bought": 1, "sold": 1, "unlabelled": 998},
                  {"bought": 333, "sold": 333, "unlabelled": 334},
                  {"bought": 5, "sold": 990, "unlabelled": 5}):
        share = flow.shares(tally)
        for chars in (flow.BAR_CHARS, 32, 10):
            bar = flow.sides_bar(share, chars=chars)
            printed = " ".join(s["text"] for s in bar["segs"]) + " " + bar["beside"]
            for key in ("bought", "sold", "unlabelled"):
                assert flow._share(share[key]) in printed


def test_the_since_alert_bar_says_how_many_contracts_it_covers():
    bar = flow.sides_bar(flow.shares(_STREAM), volume=True)
    assert _bar_texts(bar) == [("bought", "Buy 71.00%"), ("sold", "20.00%"),
                               ("unlabelled", "")]
    assert bar["beside"] == "Unknown 9.00% · of 1,000"


def test_a_part_with_no_volume_has_no_segment():
    bar = flow.sides_bar(flow.shares({"bought": 0, "sold": 0, "unlabelled": 500}))
    assert _bar_texts(bar) == [("unlabelled", "Unknown 100.00%")]
    assert bar["beside"] == ""


def test_a_narrower_bar_fits_less_text():
    wide = flow.sides_bar(flow.shares(_POLL))
    narrow = flow.sides_bar(flow.shares(_POLL), chars=32)
    assert dict(_bar_texts(wide))["sold"] == "Sell 30.00%"
    assert dict(_bar_texts(narrow))["sold"] == "30.00%"


def test_segment_widths_are_the_shares_and_tones_are_fixed_classes():
    bar = flow.sides_bar(flow.shares(_POLL))
    cls = {s["key"]: s["cls"] for s in bar["segs"]}
    assert cls["bought"].endswith("w-[62.00%]") and FILL_POS in cls["bought"]
    assert cls["sold"].endswith("w-[30.00%]") and FILL_NEG in cls["sold"]
    assert cls["unlabelled"].endswith("w-[8.00%]") and "slate" in cls["unlabelled"]
    tones = {c.rsplit(" ", 1)[0] for c in cls.values()}
    assert tones == {tone for _key, _word, tone in flow._BAR_PARTS}


def test_no_tally_no_bar():
    assert flow.sides_bar(None) is None
    assert flow.sides_bar(flow.shares({"bought": 0, "sold": 0, "unlabelled": 0})) is None


def test_alert_rows_carry_the_bars_the_shares_and_a_number_to_sort_by():
    rows = {r["id"]: r for r in flow.alert_rows(
        _VIEW, _sides({_UOA["id"]: {"poll": _POLL, "stream": _STREAM}}))}
    row = rows[_UOA["id"]]
    assert row["sides_bar"] == flow.sides_bar(flow.shares(_POLL))
    assert row["sides_after_bar"] == flow.sides_bar(flow.shares(_STREAM), volume=True)
    assert row["sides_shares"] == flow.shares(_POLL)
    assert row["sides_after_shares"] == flow.shares(_STREAM)
    assert row["sides_bought"] == 62.0
    # No estimate is None, never a zero: 0.00% bought is a real reading.
    for key in ("sides_bar", "sides_after_bar", "sides_shares",
                "sides_after_shares", "sides_bought"):
        assert rows[_XO["id"]][key] is None


def test_the_help_names_the_estimate_in_the_words_on_the_screen():
    """Present-and-absent: the bar is white and grey and says bought / sold /
    unknown, so neither hover guide may still describe the green and red one."""
    import page_help
    for page in ("/options/flow", "/desk"):
        text = page_help.HELP_MD[page]
        for word in ("bought", "sold", "unknown", "estimate"):
            assert word in text, (page, word)
        for gone in ("unlabelled", "≈ Session", flow.AFTER_LABEL, "**Buy**", "**Sell**",
                     "**bought** (green)", "**sold** (red)", "folded"):
            assert gone not in text, (page, gone)


def test_the_flow_help_names_the_controls_and_the_headline_limits():
    import page_help
    from pages.options import flow_alerts_picks as picks
    text = page_help.HELP_MD["/options/flow"]
    for name in [*picks.VIEWS.values(), *picks.SIDES.values(), *picks.ORDERS.values(),
                 "Replay session", "Yesterday's alerts, one day on"]:
        assert name in text, name
    for limit in ("at least 10 alerts", "by 40 points", "60% or more"):
        assert limit in text


def test_alert_rows_without_a_sides_view_are_unchanged_but_for_the_empty_field():
    for row in flow.alert_rows(_VIEW):
        assert row["sides"] == "" and row["sides_after"] == ""
    assert [r["id"] for r in flow.alert_rows(_VIEW)] \
        == [r["id"] for r in flow.alert_rows(_VIEW, None)]


def test_an_estimate_from_another_day_is_not_shown():
    # The sides view is only published once a contract is flagged, so a quiet
    # morning still holds yesterday's: its date is what says so.
    stale = _sides({_UOA["id"]: {"poll": _POLL, "stream": None}}, date="2026-08-08")
    assert all(r["sides"] == "" for r in flow.alert_rows(_VIEW, stale))


@pytest.mark.parametrize("bad", [5, "x", [], {"contracts": 5},
                                 {"date": _VIEW["date"], "contracts": None}])
def test_alert_rows_survive_a_malformed_sides_view(bad):
    assert all(r["sides"] == "" for r in flow.alert_rows(_VIEW, bad))


def test_the_public_origin_hides_an_estimate_not_marked_public(monkeypatch):
    private = _sides({}, public=False)
    public = _sides({}, public=True)
    _public(monkeypatch, True)
    assert flow.sides_view_shown(private) is None
    assert flow.sides_view_shown({"contracts": {}}) is None     # no flag: closed
    assert flow.sides_view_shown({**public, "public": "true"}) is None
    assert flow.sides_view_shown(public) is public
    _public(monkeypatch, False)
    assert flow.sides_view_shown(private) is private            # this app shows it
