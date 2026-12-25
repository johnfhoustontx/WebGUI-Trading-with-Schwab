"""The Flow Alerts page's model: one row per symbol, the headline, the words."""
import datetime as dt
import math
import re
from zoneinfo import ZoneInfo

import pytest

from pages.options import flow_alerts_model as m

CT = ZoneInfo("America/Chicago")
HALF, FULL = dt.date(2026, 12, 24), dt.date(2026, 12, 23)
FIELDS = {
    "big_delta": {"strike": 681.0, "expiry": "2026-12-24", "dte": 0, "volume": 236197,
                  "delta_notional": 9.32e9, "pct_of_gross": 0.274},
    "uoa": {"strike": 143.0, "expiry": "2026-12-28", "dte": 4, "volume": 54655, "oi": 2248,
            "vol_oi": 24.31, "premium": 1.785e7},
    "crossover": {"call_prem": 89450.0, "put_prem": 134580.0},
    "gamma_flip": {"spot": 265.6, "flip": 266.02},
    "hiro_surge": {"impact": -2.79e9, "mult": 3.23, "window_min": 15, "spot": 671.36},
    "hiro_flip": {"cum": 6.49e9, "spot": 7315.7},
}
SIDES = {"big_delta": "call", "uoa": "call", "crossover": "puts_over",
         "gamma_flip": "to_positive", "hiro_surge": "dealers_selling", "hiro_flip": "to_buying"}


def at(hhmm, day=HALF):
    h, mi = map(int, hhmm.split(":"))
    return int(dt.datetime(day.year, day.month, day.day, h, mi, tzinfo=CT).timestamp())


_n = iter(range(10 ** 6))


def raw(kind="uoa", side=None, when="10:00", symbol="QQQ", day=HALF, **over):
    ts = at(when, day) if isinstance(when, str) else when
    side = side or SIDES[kind]
    return {"type": kind, "side": side, "symbol": symbol, "ts": ts,
            "id": f"{symbol}|{kind}|{side}|{next(_n)}", **FIELDS[kind], **over}


def alerts(*rows, day=HALF):
    return m.alerts_of(list(rows), day)


def contracts(calls, puts, when, day=HALF):
    return ([raw("uoa", "call", when, day=day) for _ in range(calls)]
            + [raw("big_delta", "put", when, day=day) for _ in range(puts)])


def head(*rows, day=HALF):
    return m.headline(m.alerts_of(list(rows), day), m.columns_of(day))


# ── alerts ───────────────────────────────────────────────────────────────────
JUNK = [None, [], "x", {}, {"type": "uoa"}, raw(symbol=None), raw(symbol=7),
        {**raw(), "type": "brand_new"}, {**raw(), "type": ["uoa"]}, {**raw(), "side": None},
        {**raw(), "side": {"a": 1}}]


def test_rows_are_total_over_junk():
    usable = [raw("uoa", when=None), {**raw("uoa"), "ts": "soon"}, raw("uoa", when=math.nan),
              raw("big_delta", delta_notional=math.nan, pct_of_gross="x", strike=None),
              {k: v for k, v in raw("crossover").items() if not k.endswith("prem")},
              {**raw("uoa"), "id": None}, {**raw("uoa"), "id": ["x"]}]
    got = m.alerts_of(JUNK + usable, HALF)
    assert len(got) == len(usable)
    cols = m.columns_of(HALF)
    rows = m.grid(got, cols, "count")
    assert rows[0].n == len(usable)
    for a in got:
        m.words(a)
    m.totals(got, cols), m.headline(got, cols), m.frames(got, cols, "count")
    for key in m.SORTS:
        assert len(m.sorted_list(got, key, True, {})) == len(got)
    assert m.alerts_of(None) == m.alerts_of({}) == []


def test_ids_are_unique_even_when_the_feed_repeats_one():
    one = raw()
    ids = [a.id for a in alerts(one, dict(one), {**one, "id": None})]
    assert len(set(ids)) == 3 and ids[0] == one["id"]


def test_a_time_from_another_day_is_no_time():
    assert alerts(raw(when=0), raw(when=at("10:00", FULL)))[0].ts is None
    assert alerts(raw(when=at("10:00", FULL)))[0].ts is None


def test_side_and_kind_of_each_type():
    got = {a.type: (a.kind, a.side) for a in alerts(*(raw(k) for k in FIELDS))}
    assert got == {"big_delta": ("outsized", "call"), "uoa": ("unusual", "call"),
                   "crossover": ("shift", "put"), "gamma_flip": ("hedging", None),
                   "hiro_surge": ("hedging", None), "hiro_flip": ("hedging", None)}


# ── columns ──────────────────────────────────────────────────────────────────
def test_columns_on_a_full_day_and_a_half_day():
    full, half = m.columns_of(FULL), m.columns_of(HALF)
    assert (len(full), len(half)) == (15, 9)
    assert [c.label for c in half] == ["Pre-open", "08:30", "09:00", "09:30", "10:00",
                                       "10:30", "11:00", "11:30", "12:00 on"]
    assert full[-1].label == "15:00 on"
    assert half[7].spoken == "11:30 to 12:00"
    assert len({c.key for c in full}) == 15


def test_an_alert_on_the_boundary_belongs_to_the_later_column():
    cols = m.columns_of(HALF)

    def label(when):
        return cols[m.column_index(alerts(raw(when=when))[0], cols)].label
    assert [label(w) for w in ("08:00", "08:29", "08:30", "09:00", "11:59", "12:00", "13:37")] == [
        "Pre-open", "Pre-open", "08:30", "09:00", "11:30", "12:00 on", "12:00 on"]


def test_an_alert_without_a_time_counts_but_has_no_column():
    got = alerts(raw(), raw(when=None))
    cols = m.columns_of(HALF)
    assert m.column_index(got[1], cols) is None
    row = m.grid(got, cols, "count")[0]
    assert row.n == 2 and sum(map(sum, row.cells)) == 1
    assert sum(map(sum, m.totals(got, cols))) == 1


# ── the headline ─────────────────────────────────────────────────────────────
def test_the_day_of_the_mockup():
    title, detail = head(*contracts(43, 7, "09:10"), *contracts(40, 7, "11:10"),
                         *contracts(6, 13, "11:30"), *contracts(6, 13, "11:45"))
    assert title == "Calls led the alerts until 11:30, then puts"
    assert detail == ("Before 11:30, 83 of 97 contract alerts were calls. "
                      "Since then, 26 of 38 were puts.")


def test_a_change_from_puts_to_calls():
    title, detail = head(*contracts(2, 18, "09:10"), *contracts(15, 5, "10:30"))
    assert title == "Puts led the alerts until 10:30, then calls"
    assert detail.startswith("Before 10:30, 18 of 20 contract alerts were puts.")


@pytest.mark.parametrize("before, after", [
    ((69, 31), (30, 70)),           # 39 points
    ((9, 0), (0, 40)),              # nine alerts on one part
    ((100, 0), (51, 49)),           # both parts call-led
    ((60, 40), (10, 10)),           # the second part is even
])
def test_no_change_of_side_without_a_real_one(before, after):
    title, _ = head(*contracts(*before, "10:10"), *contracts(*after, "10:40"))
    assert "until" not in title


def test_forty_points_exactly_is_a_change():
    assert "until" in head(*contracts(70, 30, "10:10"), *contracts(30, 70, "10:40"))[0]


def test_a_tie_goes_to_the_later_split():
    # Nothing traded between 10:30 and 11:00, so both splits part the day alike.
    assert "until 11:00" in head(*contracts(10, 0, "10:10"), *contracts(0, 10, "11:10"))[0]


def test_a_lead_at_60_percent():
    assert head(*contracts(12, 8, "10:00")) == (
        "Calls lead the alerts", "12 of 20 contract alerts are on calls.")
    assert head(*contracts(8, 12, "10:00"))[0] == "Puts lead the alerts"


def test_about_even():
    assert head(*contracts(59, 41, "10:00")) == (
        "Calls and puts are about even", "59 of 100 contract alerts are on calls.")


def test_too_few_to_say():
    title, detail = head(*contracts(9, 0, "10:00"), raw("crossover"))
    assert title == "10 alerts so far today"
    assert "calls" not in title and "lead" not in detail.lower()
    assert head(raw())[0] == "1 alert so far today"


def test_shifts_and_hedging_are_not_counted_in_the_headline():
    noise = [raw("crossover") for _ in range(50)] + [raw("hiro_surge") for _ in range(50)]
    assert head(*contracts(12, 8, "10:00"), *noise)[1].startswith("12 of 20 ")


def test_an_untimed_alert_is_in_the_lead_and_not_in_the_split():
    rows = [*contracts(9, 0, "10:10"), *contracts(0, 10, "10:40"), raw("uoa", "call", None)]
    assert "until" not in head(*rows)[0]
    assert head(*rows)[1] == "10 of 20 contract alerts are on calls."


# ── filters ──────────────────────────────────────────────────────────────────
def test_keep_and_counts():
    got = alerts(*(raw(k) for k in FIELDS), raw("uoa", "put"))
    assert len(m.keep(got, "all", frozenset())) == 7
    assert [a.kind for a in m.keep(got, "call", frozenset())] == ["outsized", "unusual"]
    assert [a.kind for a in m.keep(got, "put", frozenset({"unusual"}))] == ["shift"]
    assert m.chip_counts(got, "all") == {"outsized": 1, "unusual": 2, "shift": 1, "hedging": 3}
    assert m.chip_counts(got, "put")["hedging"] == 0
    assert list(m.chip_counts([], "all").values()) == [0, 0, 0, 0]


def test_one_hidden_hedging_type_hides_nothing():
    assert m.hidden_kinds(["hiro_surge"]) == frozenset()
    assert m.hidden_kinds(["hiro_surge", "hiro_flip", "uoa"]) == {"unusual"}


def test_the_hedging_chip_writes_all_three():
    on = m.saved_after(["hiro_surge", "retired", 7], "hedging")
    assert on == ["gamma_flip", "hiro_flip", "hiro_surge"]
    assert m.hidden_kinds(on) == {"hedging"}
    assert m.saved_after(on, "hedging") == []


def test_a_new_type_arrives_shown():
    everything = m.saved_after(m.saved_after(["uoa"], "outsized"), "shift")
    assert "hedging" not in m.hidden_kinds(everything)


@pytest.mark.parametrize("saved", (None, "uoa", 5, {}, [None, [], {}]))
def test_a_bad_saved_setting_hides_nothing(saved):
    assert m.hidden_kinds(saved) == frozenset()
    assert m.saved_after(saved, "unusual") == ["uoa"]


# ── the grid ─────────────────────────────────────────────────────────────────
def test_order():
    got = alerts(raw(symbol="B", when="09:00"), raw(symbol="B", when="09:00"),
                 raw(symbol="$C", when="10:00"), raw(symbol="A", when="11:00"),
                 raw(symbol="A", when="08:40"), raw(symbol="D", when=None))
    cols = m.columns_of(HALF)

    def names(order):
        return [r.symbol for r in m.grid(got, cols, order)]
    assert names("count") == ["A", "B", "$C", "D"]
    assert names("latest") == ["A", "$C", "B", "D"]
    assert names("name") == ["A", "B", "$C", "D"]


def test_cells_count_calls_hedging_and_puts():
    got = alerts(raw("uoa", "call"), raw("crossover"), raw("hiro_flip"), raw("uoa", "put"))
    assert m.grid(got, m.columns_of(HALF), "count")[0].cells[4] == (1, 1, 2)


def test_an_outsized_bet_outranks_a_larger_premium():
    got = alerts(raw("uoa", premium=9e12), raw("big_delta", delta_notional=2e6),
                 raw("big_delta", delta_notional=3e6), raw("hiro_flip", cum=9e13))
    assert m.biggest(got).amount == 3e6
    assert m.biggest(got[:1]).type == "uoa"


def test_the_chosen_symbol_does_not_hop():
    rows = m.grid(alerts(raw(symbol="A"), raw(symbol="A"), raw(symbol="B")),
                  m.columns_of(HALF), "count")
    assert m.chosen(rows, None, None) == "A"
    assert m.chosen(rows, None, "B") == "B"
    assert m.chosen(rows, "B", "A") == "B"


def test_it_moves_on_when_filtered_out():
    rows = m.grid(alerts(raw(symbol="A")), m.columns_of(HALF), "count")
    assert m.chosen(rows, "GONE", "ALSO") == "A"
    assert m.chosen([], "A", "A") is None


# ── the list ─────────────────────────────────────────────────────────────────
def test_size_sorts_inside_each_type():
    got = alerts(raw("uoa", premium=9e12), raw("big_delta", delta_notional=1.0),
                 raw("uoa", premium=5.0), raw("big_delta", delta_notional=2.0))
    assert [a.amount for a in m.sorted_list(got, "size", True, {})] == [2.0, 1.0, 9e12, 5.0]
    assert [a.amount for a in m.sorted_list(got, "size", False, {})] == [1.0, 2.0, 5.0, 9e12]


def test_missing_values_sort_last_both_ways():
    got = alerts(raw(when="09:00"), raw(when=None), raw(when="10:00"))
    for reverse in (True, False):
        assert m.sorted_list(got, "time", reverse, {})[-1].ts is None
    sides = {got[0].id: .2, got[2].id: .9}
    assert [a.id for a in m.sorted_list(got, "bought", True, sides)] == [
        got[2].id, got[0].id, got[1].id]
    assert m.sorted_list(got, "bought", False, sides)[-1].id == got[1].id
    odd = alerts(raw("uoa", vol_oi=None), raw("uoa", vol_oi=3.0))
    for reverse in (True, False):
        assert m.sorted_list(odd, "odd", reverse, {})[-1].odd is None


def test_newest_first_is_the_time_sort_reversed():
    got = alerts(raw(when="09:00", symbol="A"), raw(when="10:00", symbol="B"))
    assert [a.symbol for a in m.sorted_list(got, "time", True, {})] == ["B", "A"]


# ── words ────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("kind, side, what, size, unit, odd, say", [
    ("big_delta", "call", "681 call", "$9.32B", "exposure", "27.4% of QQQ flow",
     "236,197 contracts traded, 27.4% of all the directional exposure in QQQ."),
    ("uoa", "put", "143 put, Dec 28", "$17.85M", "premium", "24.3× open interest",
     "54,655 contracts traded against 2,248 already open."),
    ("crossover", "puts_over", "Puts over calls", "$134.58K vs $89.45K", "", "50% ahead",
     "Put premium overtook the other side. A move in the stock alone can cause this."),
    ("gamma_flip", "to_positive", "Now damping", "265.60", "spot", "flip level 266.02",
     "Spot crossed the flip level. Dealer hedging now damps moves."),
    ("gamma_flip", "to_negative", "Now amplifying", "265.60", "spot", "flip level 266.02",
     "Spot crossed the flip level. Dealer hedging now amplifies moves."),
    ("hiro_surge", "dealers_selling", "Dealers selling", "≈$2.79B", "in 15 min", "3.2× normal",
     "Modelled dealer hedging ran several times its normal size. An estimate."),
    ("hiro_flip", "to_buying", "Now buying", "≈$6.49B", "net today", "changed sign",
     "The day's modelled hedging total changed sign to buying. An estimate."),
])
def test_each_type_has_its_words(kind, side, what, size, unit, odd, say):
    got = m.words(alerts(raw(kind, side))[0])
    assert got == {"what": what, "size": size, "unit": unit, "odd": odd, "say": say}


def test_a_shift_turns_to_a_multiple_at_three_times():
    def odd(call, put):
        return m.words(alerts(raw("crossover", "calls_over", call_prem=call, put_prem=put))[0])["odd"]
    assert odd(290.0, 100.0) == "190% ahead"
    assert odd(300.0, 100.0) == "3.0× the puts"
    assert odd(300.0, 0.0) == ""


def test_model_figures_keep_the_approx_mark():
    w = m.words(alerts(raw("hiro_flip", "to_selling", cum=-3.1e8))[0])
    assert w["size"] == "≈ −$310.00M" and "estimate" in w["say"]


def test_a_missing_figure_is_left_out_not_zero():
    bare = {"strike": None, "expiry": None, "dte": None, "volume": None, "oi": None,
            "vol_oi": None, "premium": None, "delta_notional": math.nan, "pct_of_gross": None,
            "call_prem": None, "put_prem": None, "spot": None, "flip": None, "impact": None,
            "mult": None, "window_min": None, "cum": None}
    for kind in FIELDS:
        w = m.words(alerts({**raw(kind), **bare})[0])
        assert w["what"] and w["size"] == ""
        assert not re.search(r"\d", "".join(w.values())), (kind, w)
        assert not re.search("nan|None", "".join(w.values()))


def test_a_half_strike_and_an_undated_contract():
    assert m.words(alerts(raw("uoa", strike=737.5, dte=0))[0])["what"] == "737.5 call"
    assert m.words(alerts(raw("uoa", dte=3, expiry="soon"))[0])["what"] == "143 call"


def test_no_word_claims_a_direction():
    for kind in FIELDS:
        text = " ".join(m.words(alerts(raw(kind))[0]).values()).lower()
        assert not re.search("bull|bear|buyer|seller|bet on", text)


# ── yesterday ────────────────────────────────────────────────────────────────
def row(verdict, ratio=None, **over):
    return {"alert_id": "x", "symbol": "NVDA", "side": "call", "strike": 190.0,
            "expiry": "2026-12-28", "volume": 1000, "oi_prev": 500, "oi_next": 200,
            "verdict": verdict, "oi_ratio": ratio, **over}


def test_followup_sentence_for_the_mockup_day():
    rows = ([row("expired")] * 136 + [row("closed", -.6)] * 4 + [row("mixed", .1)] * 27)
    got = m.followup(rows, "2026-12-23")
    assert got["sentence"] == (
        "Of 167 contracts flagged on Wed Dec 23, 136 expired that day and cannot be read. "
        "Of the other 31, 4 mostly closed old positions, 27 were mixed, and none mostly "
        "opened new ones.")
    assert len(got["rows"]) == 31


def test_followup_order_and_figures():
    got = m.followup([row("mixed", .1), row(None, symbol="WAIT"), row("closed", -.8),
                      row("none", None), None, "x"], "2026-12-23")["rows"]
    assert [r["change"] for r in got] == ["−80.0%", "+10.0%", "", ""]
    assert got[-1]["symbol"] == "WAIT"
    assert got[-1]["volume"] == got[-1]["oi"] == ""
    assert got[0]["contract"] == "190 call, Dec 28"
    assert got[0]["oi"] == "500 → 200" and got[0]["volume"] == "1,000"
    assert got[0]["reading"] == "Mostly closed"


def test_followup_all_waiting():
    got = m.followup([row(None)] * 3 + [row("expired")] * 2, "2026-12-23")
    assert got["sentence"].endswith("The other 3 are waiting for today's open interest.")
    assert "none" not in got["sentence"]


def test_followup_of_nothing():
    for junk in (None, [], {}, [None, 3]):
        assert m.followup(junk) is None


# ── replay ───────────────────────────────────────────────────────────────────
def replayed(f, n_rows, n_cols):
    cells = [[[0, 0, 0] for _ in range(n_cols)] for _ in range(n_rows)]
    for _minute, r, c, side, _kind in f["alerts"]:
        if c is not None:
            cells[r][c]["chp".index(side)] += 1
    return cells


@pytest.mark.parametrize("order", m.ORDERS)
def test_last_frame_is_the_resting_page(order):
    got = alerts(*contracts(12, 8, "09:10"), raw("hiro_flip", symbol="SPY", when="10:00"),
                 raw("big_delta", symbol="SPY", when="12:10"), raw("uoa", symbol="A", when=None),
                 raw("crossover", symbol="SPY", when="08:10"))
    cols = m.columns_of(HALF)
    rows, f = m.grid(got, cols, order), m.frames(got, cols, order)
    assert replayed(f, len(rows), len(cols)) == [[list(c) for c in r.cells] for r in rows]
    assert [sum(1 for a in f["alerts"] if a[1] == i) for i in range(len(rows))] == [
        r.n for r in rows]
    last = {}
    for _i, r, aid in f["big"]:
        last[r] = aid
    assert [last[i] for i in range(len(rows))] == [r.biggest.id for r in rows]
    assert tuple(f["heads"][-1][1:]) == m.headline(got, cols)
    minutes = [a[0] for a in f["alerts"]]
    assert minutes == sorted(minutes) and f["t"] == sorted(set(minutes))


def test_replay_headline_names_the_time_the_count_and_the_latest():
    got = alerts(raw("big_delta", when="10:42"), raw("uoa", when="11:00"))
    f = m.frames(got, m.columns_of(HALF), "count")
    assert f["heads"][0][1:] == ["10:42 CT, 1 alert so far", "Latest: QQQ 681 call, outsized bet"]
    f = m.frames(alerts(raw("crossover"), raw("uoa", when="11:00")), m.columns_of(HALF), "count")
    assert f["heads"][0][2] == "Latest: QQQ puts over calls, premium shift"


def test_no_frames_without_a_time():
    f = m.frames(alerts(raw(when=None)), m.columns_of(HALF), "count")
    assert f["alerts"] == [] and f["t"] == []


def test_the_model_never_imports_the_page():
    src = open(m.__file__, encoding="utf-8").read()
    assert not re.search(r"^\s*(from|import) .*(\bflow\b|gamma|services|nicegui|bus_client)", src, re.M)
