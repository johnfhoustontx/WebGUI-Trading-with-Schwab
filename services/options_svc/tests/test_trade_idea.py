"""The hourly trade idea: selection, normalisation, the card, the push, the slot.

The fixtures are shaped like the rows prod's ``cache:options:scan`` actually
carried on 2026-09-16 -- a credit row keeps its money PER SHARE and its strikes in
flat fields; a directional row keeps its money PER CONTRACT and a ``legs`` list.
Those two units are the trap this feature most easily falls into, so the
economics tests assert dollar figures from each shape.
"""
import datetime as dt
import io
from zoneinfo import ZoneInfo

import pytest

from services.options_svc import handlers, push_notify, scheduler
from services.options_svc import trade_idea as T
from services.options_svc import trade_idea_card as C
from shared import market_calendar as mc

_CT = ZoneInfo("America/Chicago")
NOW = dt.datetime(2026, 9, 17, 10, 35, tzinfo=_CT)     # a Thursday


def pcs(**over):
    row = {"id": "SPY_PCS_2026-09-25_740.0_735.0", "symbol": "SPY", "type": "PCS",
           "trade_type": "SWING", "expiration": "2026-09-25", "dte": 8,
           "short_strike": 740.0, "long_strike": 735.0, "width": 5.0,
           "credit": 1.25, "commission": 2.6, "net_credit": 1.224,
           "pop_pct": 78.0, "underlying_price": 759.38,
           "composite_score": 70.0, "grade": "Good", "em_to_expiry": 12.7}
    row.update(over)
    return row


def long_put(**over):
    row = {"id": "MU_LONG_PUT_2026-09-21_940.0", "symbol": "MU", "type": "LONG_PUT",
           "strategy_label": "Long Put", "bias": "bearish",
           "legs": [{"kind": "put", "side": "long", "strike": 940.0,
                     "expiration": "2026-09-21", "qty": 1}],
           "expiration": "2026-09-21", "dte": 5, "pop_pct": 38.8,
           "underlying_price": 932.95, "net_debit": 2515.0, "net_credit": None,
           "commission": 1.3, "composite_score": 79.0, "grade": "Good",
           "earnings_status": "upcoming", "earnings_date": "2026-09-22"}
    row.update(over)
    return row


def long_call(**over):
    row = long_put(id="NVDA_LONG_CALL", symbol="NVDA", type="LONG_CALL",
                   strategy_label="Long Call", bias="bullish",
                   legs=[{"kind": "call", "side": "long", "strike": 190.0,
                          "expiration": "2026-09-26", "qty": 1}],
                   expiration="2026-09-26", underlying_price=186.4, net_debit=410.0,
                   commission=0.65, earnings_date=None)
    row.update(over)
    return row


# ── economics: one payoff function, both units ──────────────────────────────
def test_a_credit_row_is_per_share_so_its_dollars_are_times_100():
    idea = T.normalize(pcs())
    assert idea["entry_cash"] == pytest.approx(122.4)
    assert idea["max_profit"] == pytest.approx(122.4)
    assert idea["max_loss"] == pytest.approx(377.6)       # 5 wide x 100 - 122.40
    assert idea["breakevens"] == [pytest.approx(738.78)]
    assert [(lg["side"], lg["kind"], lg["strike"]) for lg in idea["legs"]] == [
        ("short", "put", 740.0), ("long", "put", 735.0)]


def test_a_directional_row_is_per_contract_and_includes_commission():
    idea = T.normalize(long_put())
    assert idea["max_loss"] == pytest.approx(2516.3)
    assert idea["max_profit"] == pytest.approx(94000 - 2516.3)   # the stock to zero
    assert idea["breakevens"] == [pytest.approx(914.84, abs=0.01)]


def test_a_long_call_has_unlimited_profit_and_bounded_loss():
    idea = T.normalize(long_call())
    assert idea["max_profit"] is None
    assert idea["max_loss"] == pytest.approx(410.65)
    assert idea["breakevens"] == [pytest.approx(194.11, abs=0.01)]


def test_an_iron_condor_reads_its_call_side_from_call_short_and_call_long():
    idea = T.normalize(pcs(type="IC", call_short=775.0, call_long=780.0,
                           net_credit=1.42, id="SPY_IC"))
    assert sorted((lg["kind"], lg["side"], lg["strike"]) for lg in idea["legs"]) == [
        ("call", "long", 780.0), ("call", "short", 775.0),
        ("put", "long", 735.0), ("put", "short", 740.0)]
    assert idea["max_profit"] == pytest.approx(142.0)
    assert idea["max_loss"] == pytest.approx(358.0)
    assert idea["breakevens"] == [pytest.approx(738.58), pytest.approx(776.42)]


def test_a_naked_short_call_has_unlimited_loss():
    row = long_call(type="SHORT_CALL", net_debit=None, net_credit=300.0,
                    legs=[{"kind": "call", "side": "short", "strike": 190.0,
                           "expiration": "2026-09-26", "qty": 1}])
    assert T.normalize(row)["max_loss"] is None


def test_a_multi_expiry_or_share_leg_row_cannot_be_drawn():
    cal = long_call(legs=[
        {"kind": "call", "side": "short", "strike": 190.0, "expiration": "2026-09-26", "qty": 1},
        {"kind": "call", "side": "long", "strike": 190.0, "expiration": "2026-10-16", "qty": 1}])
    stock = long_call(legs=[{"kind": "stock", "side": "long", "strike": None, "qty": 1}])
    assert T.normalize(cal) is None
    assert T.normalize(stock) is None
    assert T.normalize(pcs(short_strike=None)) is None


# ── selection ───────────────────────────────────────────────────────────────
def test_candidates_keep_only_eligible_grades_and_bounded_known_trades():
    naked = long_call(id="NAKED", type="SHORT_CALL", net_debit=None, net_credit=300.0,
                      grade="Strong",
                      legs=[{"kind": "call", "side": "short", "strike": 190.0,
                             "expiration": "2026-09-26", "qty": 1}])
    scan = {"signals_swing": [pcs(), pcs(id="M", grade="Marginal"),
                              pcs(id="NOPOP", pop_pct=None)],
            "signals_directional": [long_call(), naked,
                                    long_put(id="EARN", earnings_date="2026-09-18")],
            "signals_0dte": []}
    ids = {i["id"] for i in T.candidates(scan)}
    assert ids == {pcs()["id"], long_call()["id"]}


def test_a_single_option_the_scanner_flags_through_a_report_never_posts():
    """The scanner's single-leg pass stamps ``spans_earnings`` and the report
    date on a row held through a report (options-scanner
    ``test_directional_earnings.py``); the flag alone keeps it off the feed."""
    flagged = long_call(id="FLAG", spans_earnings=True)
    scan = {"signals_directional": [flagged, long_put()]}
    assert {i["id"] for i in T.candidates(scan)} == {long_put()["id"]}


def test_a_report_after_expiration_does_not_block_a_trade():
    assert [i["id"] for i in T.candidates({"signals_directional": [long_put()]})] == [
        long_put()["id"]]


def test_a_trade_expiring_today_is_not_posted_and_dte_is_recounted():
    scan = {"signals_swing": [pcs(expiration="2026-09-17", dte=1)],
            "signals_directional": [long_call(dte=99)]}
    ideas = T.candidates(scan, today=NOW.date())
    assert [i["id"] for i in ideas] == [long_call()["id"]]
    assert ideas[0]["dte"] == 9                     # Sep 17 -> Sep 26, not the stale 99
    assert len(T.candidates(scan, today=NOW.date(), min_dte=0)) == 2


def test_min_score_is_a_floor_on_top_of_the_grade():
    scan = {"signals_swing": [pcs(composite_score=64.0)]}
    assert T.candidates(scan, min_score=65) == []


def test_pick_prefers_score_over_grade_and_never_repeats_a_trade():
    # A Good can outscore a Strong (a debit row is Strong only when excellent on
    # every quality gate), and the higher score posts.
    strong = T.normalize(pcs(id="S", symbol="IWM", grade="Strong", composite_score=78))
    good = T.normalize(long_call(composite_score=79))
    assert T.pick([strong, good])["id"] == good["id"]
    assert T.pick([strong, good], {"ids": [good["id"]]})["id"] == "S"
    assert T.pick([good], {"ids": [good["id"]]}) is None


def test_pick_breaks_a_score_tie_toward_the_better_grade():
    strong = T.normalize(pcs(id="S", symbol="IWM", grade="Strong", composite_score=80))
    good = T.normalize(long_call(composite_score=80))
    assert T.pick([good, strong])["id"] == "S"


def test_pick_prefers_a_symbol_not_yet_posted_today_even_at_a_lower_score_and_grade():
    spy_strong = T.normalize(pcs(id="S", grade="Strong", composite_score=95))
    nvda_good = T.normalize(long_call(composite_score=60))
    assert T.pick([spy_strong, nvda_good], {"symbols": ["SPY"]})["id"] == nvda_good["id"]
    # ...but a posted symbol still beats posting nothing.
    assert T.pick([spy_strong], {"symbols": ["SPY"]})["id"] == "S"


def test_variety_only_splits_an_equal_score_and_grade():
    # The structure posted last hour does not hand the slot to a weaker trade...
    a = T.normalize(pcs(id="A", symbol="IWM", composite_score=90))
    b = T.normalize(long_call(composite_score=70))
    assert T.pick([a, b], {"last_type": "PCS"})["id"] == "A"
    # ...it only decides between trades that tie on score and grade.
    c = T.normalize(long_call(composite_score=90))
    assert T.pick([a, c], {"last_type": "PCS"})["id"] == c["id"]
    assert T.pick([a, c], {"last_type": "LONG_CALL"})["id"] == "A"


# ── the risk cap: an idea over it is swapped within the scan ────────────────
#: MU's long put costs $2,516.30 a contract: over the operator's $1,500 limit.
def _dear():
    return T.normalize(long_put(composite_score=95, earnings_date=None))


def _cheap_mu(**over):
    """A cheaper bearish MU trade, graded lower than the dear one."""
    row = long_put(id="MU_LONG_PUT_900", net_debit=840.0, composite_score=70,
                   earnings_date=None,
                   legs=[{"kind": "put", "side": "long", "strike": 900.0,
                          "expiration": "2026-09-21", "qty": 1}])
    row.update(over)
    return T.normalize(row)


def test_the_cap_ships_at_1500():
    assert T.DEFAULT_MAX_RISK == 1500.0


def test_an_idea_under_the_cap_is_picked_as_before():
    cheap = T.normalize(long_call(composite_score=90))
    idea, passed = T.pick_within_risk([cheap, T.normalize(pcs())], max_risk=1500)
    assert idea["id"] == cheap["id"] and passed is None


def test_an_idea_over_the_cap_is_swapped_for_the_same_stock_and_direction():
    dear, cheap = _dear(), _cheap_mu()
    # A higher-scoring trade on another stock loses to the same-stock swap.
    other = T.normalize(long_call(composite_score=90))
    idea, passed = T.pick_within_risk([dear, other, cheap], max_risk=1500)
    assert idea["id"] == cheap["id"]
    assert passed["id"] == dear["id"]


def test_the_swap_never_crosses_direction():
    bullish_mu = _cheap_mu(id="MU_BULL", bias="bullish", composite_score=60)
    idea, passed = T.pick_within_risk([_dear(), bullish_mu], max_risk=1500)
    # The bullish MU trade is not a swap: it is the next-best idea under the cap.
    assert idea["id"] == "MU_BULL" and passed["id"] == _dear()["id"]
    assert idea["bias"] == "bullish"


def test_with_no_same_stock_swap_the_next_best_idea_under_the_cap_posts():
    low = T.normalize(pcs(id="S", symbol="IWM", composite_score=60))
    high = T.normalize(long_call(composite_score=80))
    idea, passed = T.pick_within_risk([_dear(), low, high], max_risk=1500)
    assert idea["id"] == high["id"] and passed["id"] == _dear()["id"]


def test_nothing_under_the_cap_posts_nothing_and_names_what_was_passed_over():
    idea, passed = T.pick_within_risk([_dear()], max_risk=1500)
    assert idea is None and passed["id"] == _dear()["id"]


def test_an_idea_exactly_at_the_cap_is_inside_it():
    at_cap = _dear()
    idea, passed = T.pick_within_risk([at_cap], max_risk=at_cap["max_loss"])
    assert idea["id"] == at_cap["id"] and passed is None


def test_a_cap_of_zero_or_none_is_off():
    for cap in (0, 0.0, None):
        idea, passed = T.pick_within_risk([_dear(), _cheap_mu()], max_risk=cap)
        assert idea["id"] == _dear()["id"] and passed is None


def test_the_swap_never_reposts_a_trade_already_posted_today():
    cheap = _cheap_mu()
    idea, passed = T.pick_within_risk([_dear(), cheap], {"ids": [cheap["id"]]},
                                      max_risk=1500)
    assert idea is None and passed["id"] == _dear()["id"]


def test_within_risk_reads_the_maximum_loss():
    assert T.within_risk(T.normalize(pcs()), 1500)          # $377.60
    assert not T.within_risk(_dear(), 1500)                 # $2,516.30
    assert T.within_risk(_dear(), 0)                        # 0 = off


def test_posted_state_accumulates_within_a_day_and_resets_the_next():
    idea = T.normalize(pcs())
    first = T.next_posted({}, idea, "2026-09-17")
    second = T.next_posted(first, T.normalize(long_call()), "2026-09-17")
    assert second["ids"] == [idea["id"], long_call()["id"]]
    assert second["symbols"] == ["NVDA", "SPY"]
    assert second["last_type"] == "LONG_CALL"
    assert T.todays_posted(second, "2026-09-18") == {}
    assert T.next_posted(second, idea, "2026-09-18")["ids"] == [idea["id"]]


def test_scan_age_reads_the_payload_stamp():
    scan = {"timestamp": "2026-09-17T10:31:00-05:00"}
    assert T.scan_age_min(scan, NOW) == pytest.approx(4.0)
    assert T.scan_age_min({}, NOW) is None
    assert T.scan_age_min({"timestamp": "yesterday"}, NOW) is None


def test_caption_names_everything_the_card_does():
    text = T.caption(T.normalize(long_call()))
    for part in ("NVDA", "Long Call", "Sep 26", "+190C", "Grade Good",
                 "Risk $411", "Profit Unlimited", "POP 39%"):
        assert part in text


# ── the Market Scanner's other structures ───────────────────────────────────
# ``structures_0dte`` / ``structures_swing``, shaped like the rows prod's scan
# carried on 2026-10-07: the directional row's shape (a ``legs`` list, money PER
# CONTRACT) with more legs, and a QUANTITY on a butterfly's body and on a
# backspread's bought side.
def _legs(expiration, *specs):
    return [{"kind": kind, "side": side, "strike": strike, "expiration": expiration,
             "qty": qty} for side, qty, strike, kind in specs]


def structure(**over):
    """A put debit spread; ``over`` turns it into any other structure."""
    row = {"id": "NFLX_BEAR_PUT_2026-10-09_70.0_68.0", "symbol": "NFLX",
           "type": "BEAR_PUT", "group": "VERTICAL", "strategy_label": "Put Debit Spread",
           "bias": "bearish", "expiration": "2026-10-09", "dte": 2,
           "legs": _legs("2026-10-09", ("long", 1, 70.0, "put"), ("short", 1, 68.0, "put")),
           "pop_pct": 49.4, "underlying_price": 69.08, "net_debit": 97.0,
           "net_credit": None, "commission": 2.6, "composite_score": 78.9,
           "grade": "Good", "earnings_date": "2026-10-20", "em_to_expiry": 2.192}
    row.update(over)
    return row


def put_butterfly(**over):
    return structure(**{
        "id": "AAL_BUTTERFLY_PUT_2026-10-09_12.0_12.5_13.0", "symbol": "AAL",
        "type": "BUTTERFLY_PUT", "group": "BUTTERFLY", "strategy_label": "Put Butterfly",
        "bias": "neutral", "pop_pct": 45.3, "underlying_price": 12.745,
        "legs": _legs("2026-10-09", ("long", 1, 12.0, "put"), ("short", 2, 12.5, "put"),
                      ("long", 1, 13.0, "put")),
        "net_debit": 16.0, "commission": 5.2, "composite_score": 69.4,
        "earnings_date": "2026-10-22", **over})


def put_backspread(**over):
    """Entered for a $4 credit that commission all but takes: sell one, buy two."""
    return structure(**{
        "id": "META_PUT_BACKSPREAD_2026-10-09_725.0_720.0", "symbol": "META",
        "type": "PUT_BACKSPREAD", "group": "RATIO", "strategy_label": "Put Backspread",
        "pop_pct": 58.8, "underlying_price": 724.175,
        "legs": _legs("2026-10-09", ("short", 1, 725.0, "put"), ("long", 2, 720.0, "put")),
        "net_debit": None, "net_credit": 4.0, "commission": 3.9, "composite_score": 65.6,
        "earnings_date": "2026-11-04", **over})


def long_straddle(**over):
    return structure(**{
        "id": "PLTR_LONG_STRADDLE_2026-10-09_192.5_192.5", "symbol": "PLTR",
        "type": "LONG_STRADDLE", "group": "STRADDLE", "strategy_label": "Long Straddle",
        "bias": "neutral", "pop_pct": 50.7, "underlying_price": 191.575,
        "legs": _legs("2026-10-09", ("long", 1, 192.5, "call"), ("long", 1, 192.5, "put")),
        "net_debit": 584.0, "commission": 2.6, "composite_score": 61.0,
        "earnings_date": "2026-11-02", **over})


def short_strangle(**over):
    return structure(**{
        "id": "VZ_SHORT_STRANGLE_2026-10-09_47.0_45.0", "symbol": "VZ",
        "type": "SHORT_STRANGLE", "group": "STRADDLE", "strategy_label": "Short Strangle",
        "bias": "neutral", "pop_pct": 74.5, "underlying_price": 46.475,
        "legs": _legs("2026-10-09", ("short", 1, 47.0, "call"), ("short", 1, 45.0, "put")),
        "net_debit": None, "net_credit": 20.0, "commission": 2.6, "composite_score": 60.0,
        **over})


def call_calendar(**over):
    return structure(**{
        "id": "MRVL_CALENDAR_CALL_2026-10-16_280.0_280.0", "symbol": "MRVL",
        "type": "CALENDAR_CALL", "group": "CALENDAR", "strategy_label": "Call Calendar",
        "bias": "neutral", "expiration": "2026-10-16", "underlying_price": 280.91,
        "legs": [{"kind": "call", "side": "short", "strike": 280.0,
                  "expiration": "2026-10-16", "qty": 1},
                 {"kind": "call", "side": "long", "strike": 280.0,
                  "expiration": "2026-11-13", "qty": 1}],
        "net_debit": 1020.0, "composite_score": 67.2, "earnings_date": None, **over})


def _by_id(ideas):
    return {i["id"]: i for i in ideas}


def test_the_other_structures_tables_are_candidates_too():
    scan = {"structures_0dte": [structure()], "structures_swing": [put_butterfly()],
            "signals_directional": [long_call()]}
    assert set(_by_id(T.candidates(scan))) == {
        structure()["id"], put_butterfly()["id"], long_call()["id"]}


def test_a_debit_spread_from_the_structures_table_is_per_contract():
    idea = _by_id(T.candidates({"structures_0dte": [structure()]}))[structure()["id"]]
    assert idea["label"] == "Put Debit Spread" and idea["bias"] == "bearish"
    assert idea["max_loss"] == pytest.approx(99.6)          # the $97 debit + commission
    assert idea["max_profit"] == pytest.approx(100.4)       # 2 wide x 100 - 99.60
    assert idea["breakevens"] == [pytest.approx(69.0, abs=0.01)]


def test_a_butterflys_body_counts_twice():
    idea = _by_id(T.candidates({"structures_0dte": [put_butterfly()]}))[put_butterfly()["id"]]
    assert [lg["qty"] for lg in idea["legs"]] == [1, 2, 1]
    assert idea["max_loss"] == pytest.approx(21.2)          # the $16 debit + commission
    assert idea["max_profit"] == pytest.approx(28.8)        # 0.50 wide x 100 - 21.20


def test_a_backspread_is_bounded_and_a_long_straddle_keeps_its_unlimited_profit():
    ideas = _by_id(T.candidates({"structures_swing": [put_backspread(), long_straddle()]}))
    back = ideas[put_backspread()["id"]]
    assert back["entry_cash"] == pytest.approx(0.1)         # $4.00 credit - $3.90
    assert back["max_loss"] == pytest.approx(499.9)         # at the bought strike
    straddle = ideas[long_straddle()["id"]]
    assert straddle["max_profit"] is None
    assert straddle["max_loss"] == pytest.approx(586.6)


def test_an_unbounded_or_two_expiry_structure_is_never_a_candidate():
    """A short strangle's loss has no bound and a calendar has no single expiry
    payoff to draw: neither is posted, whatever it grades."""
    scan = {"structures_swing": [short_strangle(grade="Strong"),
                                 call_calendar(grade="Strong"), long_straddle()]}
    assert set(_by_id(T.candidates(scan))) == {long_straddle()["id"]}


def test_a_structure_held_through_a_report_is_not_posted():
    """The scan KEEPS long premium through earnings and flags it; the post never
    carries a trade that is open through a report."""
    scan = {"structures_swing": [long_straddle(spans_earnings=True),
                                 structure(earnings_date="2026-10-08")]}
    assert T.candidates(scan) == []


def test_the_other_structures_switch_leaves_them_out():
    scan = {"structures_0dte": [structure()], "structures_swing": [put_butterfly()],
            "signals_directional": [long_call()]}
    assert set(_by_id(T.candidates(scan, other_structures=False))) == {long_call()["id"]}


def test_the_caption_says_when_a_leg_trades_more_than_once():
    """Without the quantity a backspread reads as a one-by-one spread."""
    idea = _by_id(T.candidates({"structures_swing": [put_backspread()]}))[
        put_backspread()["id"]]
    text = T.caption(idea)
    assert "-725P / +720P x2" in text
    fly = T.caption(_by_id(T.candidates({"structures_0dte": [put_butterfly()]}))[
        put_butterfly()["id"]])
    assert "+12P / -12.5P x2 / +13P" in fly
    assert " x" not in T.caption(T.normalize(long_call()))      # one of each: unchanged


# ── the card ────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("row", [pcs(), long_put(), long_call(),
                                 pcs(type="IC", call_short=775.0, call_long=780.0),
                                 structure(), put_butterfly(), put_backspread(),
                                 long_straddle()])
def test_the_card_renders_a_2x_16_by_9_png(row):
    Image = pytest.importorskip("PIL.Image")
    png = C.render_trade_idea_png(T.normalize(row), now=NOW)
    assert png and png[:8] == b"\x89PNG\r\n\x1a\n"
    assert Image.open(io.BytesIO(png)).size == (C.WIDTH * C.SCALE, C.HEIGHT * C.SCALE)


def test_the_card_never_raises_on_garbage():
    assert C.render_trade_idea_png({"legs": "nope"}, now=NOW) is None


def test_the_chart_window_shows_every_strike_the_spot_and_the_breakevens():
    idea = T.normalize(pcs(type="IC", call_short=775.0, call_long=780.0))
    lo, hi = C.chart_window(idea)
    for mark in [lg["strike"] for lg in idea["legs"]] + idea["breakevens"] + [idea["spot"]]:
        assert lo < mark < hi


# ── the push ────────────────────────────────────────────────────────────────
def _cfg(**block):
    base = {"enabled": True, "telegram": {"bot_token": "t", "chat_id": 1},
            "discord": {"webhook_url": "https://discord/global"},
            "trade_idea": {"enabled": True, "footer": "neuralstrike.co"}, "routes": {}}
    base["trade_idea"].update(block)
    return base


def test_send_posts_the_image_to_both_channels(monkeypatch):
    sent = []
    monkeypatch.setattr(push_notify, "send_telegram_photo",
                        lambda tok, chat, name, png, cap: sent.append(("tg", chat, name, cap)))
    monkeypatch.setattr(push_notify, "send_discord_file",
                        lambda hook, name, png, cap, content_type: sent.append(("dc", hook, content_type)))
    assert push_notify.send_trade_idea(T.normalize(pcs()), now=NOW, config=_cfg()) is True
    assert sent[0][:2] == ("tg", 1) and sent[0][2].endswith("-SPY.png")
    assert sent[1] == ("dc", "https://discord/global", "image/png")


def test_the_posted_card_and_caption_are_archived_by_day(monkeypatch, tmp_path):
    monkeypatch.setattr(push_notify, "send_telegram_photo", lambda *a: None)
    monkeypatch.setattr(push_notify, "send_discord_file", lambda *a, **k: None)
    push_notify.send_trade_idea(T.normalize(pcs()), now=NOW, config=_cfg(), archive_dir=tmp_path)
    png = tmp_path / "2026-09-17" / "trade-idea-2026-09-17-1035-SPY.png"
    assert png.read_bytes()[:4] == b"\x89PNG"
    assert png.with_suffix(".txt").read_text(encoding="utf-8").startswith("Trade idea: SPY")


def test_the_archive_never_raises(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    assert T.archive(blocker, T.normalize(pcs()), b"png", "cap", NOW) is None


def test_a_trade_idea_route_overrides_the_global_channels(monkeypatch):
    hooks = []
    monkeypatch.setattr(push_notify, "send_telegram_photo", lambda *a: hooks.append(a[1]))
    monkeypatch.setattr(push_notify, "send_discord_file", lambda *a, **k: hooks.append(a[0]))
    cfg = _cfg()
    cfg["routes"] = {"trade_idea": {"discord": "https://discord/ideas", "telegram_chat_id": 9}}
    push_notify.send_trade_idea(T.normalize(pcs()), now=NOW, config=cfg)
    assert hooks == [9, "https://discord/ideas"]


def test_send_is_gated_by_both_switches():
    idea = T.normalize(pcs())
    assert push_notify.send_trade_idea(idea, now=NOW, config=_cfg(enabled=False)) is False
    off = _cfg()
    off["enabled"] = False
    assert push_notify.send_trade_idea(idea, now=NOW, config=off) is False


def test_a_render_failure_falls_back_to_text(monkeypatch):
    texts = []
    monkeypatch.setattr(push_notify.trade_idea_card, "render_trade_idea_png", lambda *a, **k: None)
    monkeypatch.setattr(push_notify, "send_telegram", lambda tok, chat, text: texts.append(text))
    monkeypatch.setattr(push_notify, "send_discord", lambda hook, embed: texts.append(embed))
    assert push_notify.send_trade_idea(T.normalize(pcs()), now=NOW, config=_cfg()) is True
    assert len(texts) == 2 and "SPY" in texts[0]


# ── the handler ─────────────────────────────────────────────────────────────
class _Env:
    def __init__(self, payload):
        self.payload = payload


class _Bus:
    def __init__(self, caches):
        self.caches = dict(caches)

    def cache_get(self, key):
        return _Env(self.caches[key]) if key in self.caches else None

    def cache_set(self, key, payload, **kw):
        self.caches[key] = payload
        return 1


def _scan(**over):
    scan = {"timestamp": "2026-09-17T10:31:00-05:00", "signals_0dte": [],
            "signals_swing": [pcs()], "signals_directional": [long_call()]}
    scan.update(over)
    return scan


@pytest.fixture
def pushes(monkeypatch):
    sent = []
    monkeypatch.setattr(push_notify, "trade_idea_config", lambda config=None: {"enabled": True})
    monkeypatch.setattr(push_notify, "send_trade_idea",
                        lambda idea, now, config=None, archive_dir=None, png=None:
                        sent.append(idea["id"]) or True)
    monkeypatch.setattr(push_notify, "trade_idea_png", lambda idea, **kw: b"PNG")
    # X is its own concern (tests below); here it must never reach the real
    # config or the on-disk x_posts.jsonl.
    monkeypatch.setattr(handlers.x_post, "post", lambda *a, **k: {"ok": True})
    return sent


def test_run_posts_one_trade_and_records_it(pushes):
    bus = _Bus({"cache:options:scan": _scan()})
    out = handlers.run_trade_idea(bus, "h1035", now=NOW)
    assert out["status"] == "posted" and len(pushes) == 1
    state = bus.caches[handlers.CACHE_TRADE_IDEA]
    assert state["posted"]["ids"] == pushes
    # The next hour, over a fresh scan, posts the OTHER trade - never the same one.
    bus.caches["cache:options:scan"] = _scan(timestamp="2026-09-17T11:31:00-05:00")
    handlers.run_trade_idea(bus, "h1135", now=NOW + dt.timedelta(hours=1))
    assert len(set(pushes)) == 2


def test_run_skips_a_stale_scan_and_says_so(pushes):
    bus = _Bus({"cache:options:scan": _scan(timestamp="2026-09-17T09:00:00-05:00")})
    out = handlers.run_trade_idea(bus, "h1035", now=NOW)
    assert out["status"] == "skipped" and out["reason"].startswith("stale scan")
    assert pushes == []


#: A half day ([early_close] in config/sessions.toml): the market closes 12:00 CT.
_HALF_DAY = dt.datetime(2026, 11, 27, 12, 40, tzinfo=NOW.tzinfo)


def _half_day_scan(at):
    """A fresh scan at ``at`` holding a spread that would post (expires next week)."""
    return _scan(timestamp=(at - dt.timedelta(minutes=8)).isoformat(),
                 signals_swing=[pcs(expiration="2026-12-04", dte=7)],
                 signals_directional=[])


def test_run_skips_a_slot_after_a_half_days_close_and_says_so(pushes):
    """2026-11-27: the 12:40, 13:40 and 14:40 slots still fired after the 12:00
    close, off scans of a closed market that passed the age check."""
    bus = _Bus({"cache:options:scan": _half_day_scan(_HALF_DAY)})
    out = handlers.run_trade_idea(bus, "h1240", now=_HALF_DAY)
    assert out["status"] == "skipped" and out["reason"] == "market closed at 12:00"
    assert pushes == []
    assert bus.caches[handlers.CACHE_TRADE_IDEA]["reason"] == "market closed at 12:00"


def test_run_still_posts_before_a_half_days_close(pushes):
    at = _HALF_DAY.replace(hour=11, minute=40)
    bus = _Bus({"cache:options:scan": _half_day_scan(at)})
    out = handlers.run_trade_idea(bus, "h1140", now=at)
    assert out["status"] == "posted" and len(pushes) == 1


def test_run_skips_when_nothing_is_eligible(pushes):
    bus = _Bus({"cache:options:scan": _scan(signals_swing=[pcs(grade="Weak")],
                                            signals_directional=[])})
    out = handlers.run_trade_idea(bus, "h1035", now=NOW)
    assert out["reason"] == "nothing eligible" and pushes == []


def test_run_swaps_an_idea_over_the_risk_cap_and_records_it(pushes):
    """2026-12-15, the operator: an idea over $1,500 is more than they will risk."""
    dear = long_put(composite_score=95, earnings_date=None, expiration="2026-09-25",
                    legs=[{"kind": "put", "side": "long", "strike": 940.0,
                           "expiration": "2026-09-25", "qty": 1}])
    cheap = long_put(id="MU_CHEAP", net_debit=840.0, composite_score=70,
                     earnings_date=None, expiration="2026-09-25",
                     legs=[{"kind": "put", "side": "long", "strike": 900.0,
                            "expiration": "2026-09-25", "qty": 1}])
    bus = _Bus({"cache:options:scan": _scan(signals_swing=[],
                                            signals_directional=[dear, cheap])})
    out = handlers.run_trade_idea(bus, "h1035", now=NOW)
    assert out["status"] == "posted" and pushes == ["MU_CHEAP"]
    assert out["swapped_from"] == {"id": dear["id"], "symbol": "MU",
                                   "label": "Long Put", "max_loss": 2516.3}


def test_run_posts_nothing_when_nothing_is_under_the_cap(pushes):
    dear = long_put(earnings_date=None, expiration="2026-09-25",
                    legs=[{"kind": "put", "side": "long", "strike": 940.0,
                           "expiration": "2026-09-25", "qty": 1}])
    bus = _Bus({"cache:options:scan": _scan(signals_swing=[], signals_directional=[dear])})
    out = handlers.run_trade_idea(bus, "h1035", now=NOW)
    assert out["status"] == "skipped" and pushes == []
    assert out["reason"] == "nothing under the $1,500 risk cap"
    assert out["swapped_from"]["id"] == dear["id"]


def test_run_reads_the_cap_from_config(pushes, monkeypatch):
    from shared.notify import switches
    monkeypatch.setattr(switches, "trade_idea_settings", lambda: {"max_risk": 0.0})
    dear = long_put(earnings_date=None, expiration="2026-09-25",
                    legs=[{"kind": "put", "side": "long", "strike": 940.0,
                           "expiration": "2026-09-25", "qty": 1}])
    bus = _Bus({"cache:options:scan": _scan(signals_swing=[], signals_directional=[dear])})
    out = handlers.run_trade_idea(bus, "h1035", now=NOW)
    assert out["status"] == "posted" and pushes == [dear["id"]]
    assert out["swapped_from"] is None


def _structures_only():
    return _scan(signals_swing=[], signals_directional=[], structures_0dte=[structure()],
                 structures_swing=[])


def test_run_posts_from_the_other_structures_tables(pushes):
    bus = _Bus({"cache:options:scan": _structures_only()})
    out = handlers.run_trade_idea(bus, "h1035", now=NOW)
    assert out["status"] == "posted" and pushes == [structure()["id"]]


def test_run_leaves_the_other_structures_out_when_their_switch_is_off(pushes, monkeypatch):
    monkeypatch.setattr(push_notify, "trade_idea_config",
                        lambda config=None: {"enabled": True, "other_structures": False})
    bus = _Bus({"cache:options:scan": _structures_only()})
    out = handlers.run_trade_idea(bus, "h1035", now=NOW)
    assert out["reason"] == "nothing eligible" and pushes == []


def test_the_other_structures_switch_ships_on():
    from shared.notify import channels
    assert channels._DEFAULTS["trade_idea"]["other_structures"] is True


def test_run_does_nothing_when_disabled(monkeypatch):
    monkeypatch.setattr(push_notify, "trade_idea_config", lambda config=None: {})
    bus = _Bus({"cache:options:scan": _scan()})
    assert handlers.run_trade_idea(bus, "h1035", now=NOW)["reason"] == "disabled"


def test_run_never_raises_on_a_dead_bus(pushes):
    class _Boom:
        def cache_get(self, k):
            raise RuntimeError("down")

        def cache_set(self, *a, **k):
            raise RuntimeError("down")

    assert handlers.run_trade_idea(_Boom(), "h1035", now=NOW)["reason"] == "no scan"


# ── the slot ────────────────────────────────────────────────────────────────
def test_the_scheduler_reads_the_configured_slots():
    assert scheduler._TRADE_IDEA_SLOTS == {
        k: (t.hour, t.minute) for k, t in mc.slot_times("trade_idea").items()}
    # Every 30 minutes in the morning, hourly in the afternoon (2026-11-21).
    slots = sorted(scheduler._TRADE_IDEA_SLOTS.values())
    assert slots == [(8, 40), (9, 10), (9, 40), (10, 10), (10, 40), (11, 10),
                     (11, 40), (12, 40), (13, 40), (14, 40)]


def test_a_late_slot_cannot_run_into_the_next():
    """``trade_idea_due`` fires a slot up to ``grace_min`` late. A grace as long
    as the gap to the next slot would let one late start stand in for two."""
    mins = sorted(h * 60 + m for h, m in scheduler._TRADE_IDEA_SLOTS.values())
    shortest_gap = min(b - a for a, b in zip(mins, mins[1:]))
    assert scheduler._TRADE_IDEA_GRACE_MIN < shortest_gap


# The quarter-hour scan starts [windows.scan] offset_min late and its last log
# line has landed up to 3.5 minutes after it starts (prod, 2026-10-29..11-06).
_SCAN_RUN_MIN = 6


def test_every_slot_reads_a_finished_scan():
    """A slot inside a scan's run reads the scan before it. At 08:35 on
    2026-11-06 that was the pre-open scan, which held nothing to post: the 08:32
    scan published one second after the slot ran."""
    ready = mc.scan_offset_min() + _SCAN_RUN_MIN
    for name, (_h, m) in scheduler._TRADE_IDEA_SLOTS.items():
        assert m % 15 >= ready, f"{name} runs before its scan has published"


def test_a_slot_fires_once_within_grace_and_never_on_a_holiday():
    ran = set()
    at = dt.datetime(2026, 9, 17, 10, 43, tzinfo=_CT)
    slot = scheduler.trade_idea_due(at, ran)
    assert slot == "h1040"
    ran.add((at.date().isoformat(), slot))
    assert scheduler.trade_idea_due(at, ran) is None
    assert scheduler.trade_idea_due(dt.datetime(2026, 9, 17, 10, 38, tzinfo=_CT), set()) is None
    assert scheduler.trade_idea_due(dt.datetime(2026, 9, 17, 10, 55, tzinfo=_CT), set()) is None
    assert scheduler.trade_idea_due(dt.datetime(2026, 12, 25, 10, 41, tzinfo=_CT), set()) is None


# ── X: the text, and the post after the private channels ───────────────────
def test_x_text_carries_the_cashtag_and_fits():
    from shared import x_text as xt
    idea = T.normalize(pcs())
    cfg = {"link": "https://neuralstrike.co", "max_tags": 4,
           "hashtags": {"trade_idea": ["#options", "#optionstrading", "#trading"]}}
    out = T.x_text(idea, cfg, today=dt.date(2026, 9, 22))
    assert "$SPY" in out.splitlines()[-1]
    assert "https://neuralstrike.co" in out
    assert "#options" in out
    assert xt.weighted_len(out) <= 280


def test_x_text_adds_0dte_only_inside_a_day():
    idea = T.normalize(pcs())
    cfg = {"max_tags": 5, "hashtags": {"trade_idea": []}}
    exp = dt.date.fromisoformat(idea["expiration"][:10])
    assert "#0DTE" in T.x_text(idea, cfg, today=exp - dt.timedelta(days=1))
    assert "#0DTE" not in T.x_text(idea, cfg, today=exp - dt.timedelta(days=5))


def test_x_text_an_index_symbol_is_one_cashtag_never_doubled():
    idea = T.normalize(pcs(symbol="$SPX"))
    out = T.x_text(idea, {"max_tags": 4, "hashtags": {"trade_idea": ["#options"]}},
                   today=dt.date(2026, 9, 17))
    assert "$$SPX" not in out
    assert out.splitlines()[-1].split().count("$SPX") == 1


def test_x_text_survives_a_malformed_config():
    idea = T.normalize(pcs())
    out = T.x_text(idea, {"hashtags": ["#oops"], "max_tags": 4}, today=dt.date(2026, 9, 17))
    assert "$SPY" in out


@pytest.mark.parametrize("raw", ["four", True, [4], None])
def test_x_text_a_malformed_max_tags_falls_back_to_the_default(raw):
    idea = T.normalize(pcs())
    out = T.x_text(idea, {"max_tags": raw, "hashtags": {"trade_idea": ["#options"]}},
                   today=dt.date(2026, 9, 17))
    assert "$SPY" in out and "#options" in out


@pytest.fixture
def idea_ready(monkeypatch):
    monkeypatch.setattr(push_notify, "trade_idea_config", lambda config=None: {"enabled": True})
    return _Bus({"cache:options:scan": _scan()})


def test_an_x_failure_still_posts_to_discord_and_telegram(idea_ready, monkeypatch):
    sent = []
    monkeypatch.setattr(push_notify, "send_trade_idea",
                        lambda idea, **kw: sent.append(kw.get("png")) or True)
    monkeypatch.setattr(push_notify, "trade_idea_png", lambda idea, **kw: b"PNG")

    def boom(*a, **k):
        raise RuntimeError("x down")
    monkeypatch.setattr(handlers.x_post, "post", boom)
    res = handlers.run_trade_idea(idea_ready, "h1035", now=NOW)
    assert res["status"] == "posted" and sent == [b"PNG"]
    assert res["x"]["ok"] is False


def test_the_x_post_gets_the_same_png(idea_ready, monkeypatch):
    got = {}
    monkeypatch.setattr(push_notify, "send_trade_idea", lambda idea, **kw: True)
    monkeypatch.setattr(push_notify, "trade_idea_png", lambda idea, **kw: b"PNG")
    monkeypatch.setattr(handlers.x_post, "post",
                        lambda bus, text, png, **kw: got.update(png=png, kind=kw["kind"])
                        or {"ok": True})
    handlers.run_trade_idea(idea_ready, "h1035", now=NOW)
    assert got == {"png": b"PNG", "kind": "trade_idea"}


def test_a_failed_private_send_never_reaches_x(idea_ready, monkeypatch):
    called = []
    monkeypatch.setattr(push_notify, "send_trade_idea", lambda idea, **kw: False)
    monkeypatch.setattr(push_notify, "trade_idea_png", lambda idea, **kw: b"PNG")
    monkeypatch.setattr(handlers.x_post, "post", lambda *a, **k: called.append(1))
    res = handlers.run_trade_idea(idea_ready, "h1035", now=NOW)
    assert res["reason"] == "send failed" and called == [] and "x" not in res


def test_send_uses_a_supplied_png_instead_of_rendering(monkeypatch):
    got = []
    monkeypatch.setattr(push_notify.trade_idea_card, "render_trade_idea_png",
                        lambda *a, **k: pytest.fail("rendered twice"))
    monkeypatch.setattr(push_notify, "send_telegram_photo", lambda tok, chat, name, png, cap: got.append(png))
    monkeypatch.setattr(push_notify, "send_discord_file", lambda hook, name, png, cap, content_type: got.append(png))
    png = b"\x89PNG-supplied"
    assert push_notify.send_trade_idea(T.normalize(pcs()), now=NOW, config=_cfg(), png=png) is True
    assert got == [png, png]


def test_the_trade_idea_dry_runs_to_the_x_log_end_to_end(monkeypatch, tmp_path):
    from shared.notify import x_post
    cfg = _cfg()
    cfg["x"] = {"enabled": True, "dry_run": True, "link": "https://neuralstrike.co",
                "max_tags": 4, "hashtags": {"trade_idea": ["#options"]},
                "kinds": {"trade_idea": {"enabled": True}}}
    monkeypatch.setattr(push_notify, "load_config", lambda: cfg)
    monkeypatch.setattr(x_post, "X_POSTS_LOG", tmp_path / "x_posts.jsonl")
    monkeypatch.setattr(push_notify, "send_trade_idea", lambda idea, **kw: True)
    bus = _Bus({"cache:options:scan": _scan()})
    res = handlers.run_trade_idea(bus, "h1035", now=NOW)
    assert res["status"] == "posted"
    assert res["x"]["ok"] is True and res["x"]["dry_run"] is True
    entry = bus.caches[x_post.LOG_KEY]["posts"][0]
    assert entry["status"] == "dry_run" and entry["kind"] == "trade_idea"
    assert f"${res['idea']['symbol'].lstrip('$')}" in entry["text"]
    assert entry["image"] is True
    assert (tmp_path / "x_posts.jsonl").exists()


# ── the Google Calendar event (config/notify.toml channels.trade_idea.calendar) ──
@pytest.fixture
def calendar(monkeypatch):
    """Silence the channels; record every calendar call. Switch starts ON."""
    from shared.notify import gcal, switches
    events = []
    state = {"on": True}
    monkeypatch.setattr(push_notify, "send_telegram_photo", lambda *a: None)
    monkeypatch.setattr(push_notify, "send_discord_file", lambda *a, **k: None)
    monkeypatch.setattr(push_notify, "send_telegram", lambda *a: None)
    monkeypatch.setattr(push_notify, "send_discord", lambda *a: None)
    real = switches.enabled
    monkeypatch.setattr(switches, "enabled", lambda cat, chan: state["on"]
                        if (cat, chan) == ("trade_idea", "calendar") else real(cat, chan))
    monkeypatch.setattr(switches, "calendar_settings", lambda: {
        "calendar_id": "cal@x", "lead_min": 2, "duration_min": 7})
    monkeypatch.setattr(gcal, "create_event",
                        lambda summary, description, **kw: events.append(
                            (summary, description, kw)) or True)
    return events, state


def test_a_posted_idea_creates_a_calendar_event(calendar):
    events, _ = calendar
    idea = T.normalize(pcs())
    assert push_notify.send_trade_idea(idea, now=NOW, config=_cfg()) is True
    caption = T.caption(idea)
    assert len(events) == 1
    summary, description, kw = events[0]
    assert summary == caption.splitlines()[0] and summary.startswith("Trade idea: SPY")
    assert description == caption
    assert kw == {"calendar_id": "cal@x", "lead_min": 2, "duration_min": 7}


def test_the_calendar_switch_off_creates_no_event(calendar):
    events, state = calendar
    state["on"] = False
    push_notify.send_trade_idea(T.normalize(pcs()), now=NOW, config=_cfg())
    assert events == []


def test_the_calendar_is_off_by_default():
    from shared.notify import switches
    assert switches.enabled("trade_idea", "calendar") is False


def test_a_calendar_failure_never_breaks_the_post(calendar, monkeypatch):
    from shared.notify import gcal

    def boom(*a, **k):
        raise RuntimeError("calendar down")
    monkeypatch.setattr(gcal, "create_event", boom)
    assert push_notify.send_trade_idea(T.normalize(pcs()), now=NOW, config=_cfg()) is True


def test_the_text_fallback_also_creates_the_event(calendar, monkeypatch):
    events, _ = calendar
    monkeypatch.setattr(push_notify.trade_idea_card, "render_trade_idea_png", lambda *a, **k: None)
    assert push_notify.send_trade_idea(T.normalize(pcs()), now=NOW, config=_cfg()) is True
    assert len(events) == 1


def test_a_gated_or_refused_idea_creates_no_event(calendar, monkeypatch):
    events, _ = calendar
    idea = T.normalize(pcs())
    assert push_notify.send_trade_idea(idea, now=NOW, config=_cfg(enabled=False)) is False
    monkeypatch.setattr(push_notify, "_MS_MAX_BYTES", 1)          # "too large"
    assert push_notify.send_trade_idea(idea, now=NOW, config=_cfg()) is False
    assert events == []


# ── the public site: every POSTED card also lands in deploy/site ───────────
@pytest.fixture
def site(monkeypatch):
    from services.options_svc import site_ideas
    from shared.notify import switches
    monkeypatch.setattr(switches, "site_settings",
                        lambda: {"trade_ideas": True, "keep_days": 6})
    monkeypatch.setattr(handlers.x_post, "post", lambda *a, **k: {"ok": True})
    monkeypatch.setattr(push_notify, "trade_idea_png", lambda idea, **kw: b"PNG")
    return site_ideas.SITE_ROOT


def _manifest(root):
    import json as _json
    return _json.loads((root / "ideas.json").read_text(encoding="utf-8"))


def test_a_posted_idea_is_published_to_the_site(idea_ready, site, monkeypatch):
    monkeypatch.setattr(push_notify, "send_trade_idea", lambda idea, **kw: True)
    res = handlers.run_trade_idea(idea_ready, "h1035", now=NOW)
    assert res["status"] == "posted" and res["site"] is True
    first = _manifest(site)["days"][0]["ideas"][0]
    assert first["symbol"] == res["idea"]["symbol"]
    assert first["alt"] == T.caption(res["idea"])


def test_a_posted_idea_is_new_for_the_configured_window(idea_ready, site, monkeypatch):
    """``[site] new_glow_min`` reaches the manifest, where the Desk reads it."""
    import datetime as _dt
    from shared.notify import switches
    monkeypatch.setattr(switches, "site_settings",
                        lambda: {"trade_ideas": True, "keep_days": 6, "new_glow_min": 10})
    monkeypatch.setattr(push_notify, "send_trade_idea", lambda idea, **kw: True)
    handlers.run_trade_idea(idea_ready, "h1035", now=NOW)
    until = _dt.datetime.fromisoformat(_manifest(site)["new_until"])
    assert until == NOW + _dt.timedelta(minutes=10)


def test_the_site_switch_off_publishes_nothing(idea_ready, site, monkeypatch):
    from shared.notify import switches
    monkeypatch.setattr(switches, "site_settings",
                        lambda: {"trade_ideas": False, "keep_days": 6})
    monkeypatch.setattr(push_notify, "send_trade_idea", lambda idea, **kw: True)
    res = handlers.run_trade_idea(idea_ready, "h1035", now=NOW)
    assert res["status"] == "posted" and res["site"] is False
    assert not (site / "ideas.json").exists()


def test_a_site_failure_never_costs_the_post(idea_ready, site, monkeypatch):
    from services.options_svc import site_ideas

    def boom(*a, **k):
        raise RuntimeError("disk full")
    monkeypatch.setattr(site_ideas, "publish", boom)
    monkeypatch.setattr(push_notify, "send_trade_idea", lambda idea, **kw: True)
    res = handlers.run_trade_idea(idea_ready, "h1035", now=NOW)
    assert res["status"] == "posted" and res["site"] is False


def test_an_unsent_idea_is_not_published(idea_ready, site, monkeypatch):
    monkeypatch.setattr(push_notify, "send_trade_idea", lambda idea, **kw: False)
    handlers.run_trade_idea(idea_ready, "h1035", now=NOW)
    assert not (site / "ideas.json").exists()


def test_a_text_only_post_has_no_card_to_publish(idea_ready, site, monkeypatch):
    monkeypatch.setattr(push_notify, "trade_idea_png", lambda idea, **kw: None)
    monkeypatch.setattr(push_notify, "send_trade_idea", lambda idea, **kw: True)
    res = handlers.run_trade_idea(idea_ready, "h1035", now=NOW)
    assert res["status"] == "posted" and res["site"] is False
    assert not (site / "ideas.json").exists()


# ── how each idea did: the refresh ─────────────────────────────────────────
def test_the_result_refresh_reads_the_ledger_the_stock_quote_and_daily_close(monkeypatch):
    from services.options_svc import compute, idea_ledger, site_ideas
    from shared.notify import switches
    monkeypatch.setattr(switches, "site_settings",
                        lambda: {"trade_ideas": True, "keep_days": 6, "refresh_min": 15,
                                 "live_sec": 30})
    got = {}

    def fake_refresh(quote_fn, close_fn, now, root=None, minutes_fn=None, ledger_fn=None,
                     live_sec=None):
        got.update(quote_fn=quote_fn, close_fn=close_fn, now=now, minutes_fn=minutes_fn,
                   ledger_fn=ledger_fn, live_sec=live_sec)
        return 3
    monkeypatch.setattr(site_ideas, "refresh", fake_refresh)
    rows = {("SPY", "p"): {"trade_id": "t1", "status": "OPEN", "last_mark_pnl": 10.0}}
    monkeypatch.setattr(idea_ledger, "site_rows", lambda: rows)
    assert handlers.refresh_site_idea_results(now=NOW) == 3
    assert got["quote_fn"] is compute.site_idea_quotes
    assert got["close_fn"] is compute.daily_close and got["now"] == NOW
    assert got["minutes_fn"] is compute.minute_candles
    assert got["live_sec"] == 30
    # The Ledger rows it reads are site_rows (no bus here: no live marks folded in).
    assert got["ledger_fn"]() == rows


def test_the_result_refresh_is_off_with_the_site_switch(monkeypatch):
    from services.options_svc import site_ideas
    from shared.notify import switches
    monkeypatch.setattr(switches, "site_settings",
                        lambda: {"trade_ideas": False, "keep_days": 6, "refresh_min": 15,
                                 "live_sec": 30})

    def boom(*a, **k):
        raise AssertionError("must not refresh")
    monkeypatch.setattr(site_ideas, "refresh", boom)
    monkeypatch.setattr(site_ideas, "refresh_ledger", boom)
    assert handlers.refresh_site_idea_results(now=NOW) == 0
    assert handlers.refresh_site_idea_live(None) == 0


def test_site_idea_quotes_reads_last_price_per_symbol(monkeypatch):
    from services.options_svc import compute
    raw = {"MU": {"quote": {"lastPrice": 191.2}}, "$SPX": {"quote": {"lastPrice": 6600.5}}}
    monkeypatch.setattr(compute, "matrix_quotes", lambda symbols: raw)
    assert compute.site_idea_quotes(["MU", "$SPX", "QQQ"]) == {
        "MU": 191.2, "$SPX": 6600.5, "QQQ": None}


def test_daily_close_asks_for_daily_candles_and_reads_the_date(monkeypatch):
    from services.options_svc import compute
    stamp = int(dt.datetime(2026, 10, 2, tzinfo=_CT).timestamp() * 1000)
    seen = {}

    class _C:
        def _request(self, path, params=None):
            seen.update(path=path, **params)
            return {"candles": [{"datetime": stamp, "close": 184.1}]}
    monkeypatch.setattr(compute._proxy, "schwab_client", _C())
    assert compute.daily_close("MU", "2026-10-02") == 184.1
    assert seen["path"] == "/pricehistory" and seen["frequencyType"] == "daily"


def test_the_result_slot_fires_once_per_interval_inside_the_session():
    at = dt.datetime(2026, 9, 29, 10, 16, tzinfo=_CT)
    due, slot = scheduler.site_results_due(at, None, 15)
    assert due
    assert scheduler.site_results_due(at + dt.timedelta(minutes=5), slot, 15)[0] is False
    assert scheduler.site_results_due(at + dt.timedelta(minutes=15), slot, 15)[0] is True
    assert scheduler.site_results_due(dt.datetime(2026, 9, 29, 18, 0, tzinfo=_CT), None, 15)[0] is False
    assert scheduler.site_results_due(dt.datetime(2026, 12, 25, 10, 0, tzinfo=_CT), None, 15)[0] is False


def test_the_live_slot_fires_once_per_interval_in_the_regular_session_only():
    at = dt.datetime(2026, 9, 29, 10, 16, 5, tzinfo=_CT)
    due, slot = scheduler.site_live_due(at, None, 30)
    assert due
    assert scheduler.site_live_due(at + dt.timedelta(seconds=20), slot, 30)[0] is False
    assert scheduler.site_live_due(at + dt.timedelta(seconds=30), slot, 30)[0] is True
    assert scheduler.site_live_due(at, None, 0)[0] is False                  # off
    # The live marks exist only in the regular session: not 08:10, not 15:10.
    assert scheduler.site_live_due(dt.datetime(2026, 9, 29, 8, 10, tzinfo=_CT), None, 30)[0] is False
    assert scheduler.site_live_due(dt.datetime(2026, 9, 29, 15, 10, tzinfo=_CT), None, 30)[0] is False
    assert scheduler.site_live_due(dt.datetime(2026, 12, 25, 10, 0, tzinfo=_CT), None, 30)[0] is False


def _live_bus(marks):
    from services.options_svc import ledger_live
    from shared.bus import Bus
    bus = Bus(fake=True)
    ledger_live.publish(bus, marks)
    return bus


def test_the_live_view_is_read_with_its_own_time():
    marks = {"t1": {"unrealized_pnl": 12.0, "current_value": 1.1}}
    got, as_of = handlers.live_idea_marks(_live_bus(marks))
    assert got == marks and as_of


def test_a_stale_live_view_is_not_live():
    bus = _live_bus({"t1": {"unrealized_pnl": 12.0}})
    later = dt.datetime.now(dt.timezone.utc) + dt.timedelta(
        seconds=handlers.SITE_LIVE_MAX_AGE_SEC + 5)
    assert handlers.live_idea_marks(bus, now_utc=later) == ({}, None)


def test_an_empty_or_missing_live_view_is_no_marks():
    from shared.bus import Bus
    assert handlers.live_idea_marks(None) == ({}, None)
    assert handlers.live_idea_marks(Bus(fake=True)) == ({}, None)
    assert handlers.live_idea_marks(_live_bus({})) == ({}, None)


def test_the_site_reads_each_open_idea_at_its_live_mark(monkeypatch):
    from services.options_svc import idea_ledger
    rows = {("SPY", "p"): {"trade_id": "t1", "status": "OPEN", "quantity": 1,
                           "last_mark_pnl": 10.0, "last_mark_at": "a"}}
    monkeypatch.setattr(idea_ledger, "site_rows", lambda: rows)
    got = handlers._site_ledger_rows(_live_bus({"t1": {"unrealized_pnl": 33.0}}))
    assert got[("SPY", "p")]["last_mark_pnl"] == 33.0
