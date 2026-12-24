"""The Net Premium model: what the board, the headline, the spotlight and replay
are drawn from. Pure, so every rule of the design is a value test here."""
import datetime as dt
import math
from zoneinfo import ZoneInfo

import pytest

from pages.options import gamma
from pages.options import net_prem_model as m

CT = ZoneInfo("America/Chicago")
FULL, HALF = dt.date(2026, 12, 23), dt.date(2026, 12, 24)
BASKETS = ("BIG10",)
KNOWN = gamma.net_prem_symbols()


def at(hh, mm=0, day=FULL):
    return int(dt.datetime.combine(day, dt.time(hh, mm), CT).timestamp())


def row(skew, total=100e6):
    """(call, put) dollars with this skew."""
    return total * (1 + skew / 100) / 2, total * (1 - skew / 100) / 2


def line(skews, start=None, step=60, total=100e6):
    t0 = at(8, 31) if start is None else start
    return [(t0 + i * step, *row(s, total)) for i, s in enumerate(skews)]


# The latest readings of 2026-12-24: net $M and skew %, from the design's mockup.
REAL = {
    "$SPX": (1015.45, 59.26), "$NDX": (-18.18, -19.28), "BIG10": (433.35, 52.39),
    "SPY": (396.47, 64.17), "QQQ": (-114.81, -32.27), "IWM": (1.02, 5.21),
    "DIA": (1.38, 41.95), "XLB": (.08, 87.38), "XLC": (.92, 99.09), "XLE": (.25, 52),
    "XLF": (.37, 66.84), "XLI": (.37, 71.49), "XLK": (.16, 50.06), "XLP": (-.03, -29.57),
    "XLU": (.02, 19.8), "XLV": (.77, 76.46), "XLY": (-.01, -6.73),
    "NVDA": (132.98, 54.66), "AVGO": (14.15, 65.24), "AAPL": (-3.09, -3.37),
    "META": (130.26, 83.48), "MSFT": (22.77, 87.16), "TSLA": (28.73, 30.31),
    "PLTR": (27.76, 85.38), "AMZN": (45.25, 84.62), "GOOGL": (23.98, 80.17),
    "AMD": (10.56, 13.6)}


def real_points():
    return {s: [(at(12, 54, HALF), *row(k, n * 1e6 / (k / 100)))] for s, (n, k) in REAL.items()}


# ── reading the payload ──────────────────────────────────────────────────────
def test_points_are_total_over_junk():
    good = [[at(9), 5.0, 3.0]]
    series = {"SPY": "x", "QQQ": [[1]], "IWM": [None], "DIA": [[1, "x", "y"]],
              "XLK": {}, 7: good, "$SPX": good + [None, [2]], "XLF": None}
    assert m.points_of(series, gamma._np_rows) == {"$SPX": [(at(9), 5.0, 3.0)]}
    for junk in (None, [], "x", 3):
        assert m.points_of(junk, gamma._np_rows) == {}


def test_points_are_ascending():
    rows = [[at(10), 1, 2], [at(9), 3, 4]]
    assert [p[0] for p in m.points_of({"SPY": rows}, gamma._np_rows)["SPY"]] == [at(9), at(10)]


@pytest.mark.parametrize("call,put", [(5e6, 3e6), (3e6, 5e6), (0, 0), (0, 1), (7.5e8, 1e3)])
@pytest.mark.parametrize("mode", ("dollars", "skew"))
def test_value_agrees_with_gamma_net_prem_value(call, put, mode):
    assert m.value(call, put, mode) == gamma.net_prem_value([1, call, put], mode)


def test_latest_is_the_last_row():
    got = m.latest({"SPY": line([10, 20])})["SPY"]
    assert got["ts"] == at(8, 32) and got["skew"] == pytest.approx(20)
    assert got["net"] == pytest.approx(20) and got["call"] == pytest.approx(60)


# ── the headline ─────────────────────────────────────────────────────────────
def test_basket_is_not_counted_in_the_headline():
    got = m.headline(m.latest(real_points()), BASKETS)
    assert got["title"] == "Calls lead in 21 of 26 symbols"
    assert got["detail"] == "Put-led: QQQ, XLP, $NDX, XLY and AAPL."


def _heads(**skews):
    return m.headline(m.latest({s: line([k]) for s, k in skews.items()}), BASKETS)


def test_headline_turns_round_when_puts_lead():
    assert _heads(A=-5, B=-9, C=30) == {
        "title": "Puts lead in 2 of 3 symbols", "detail": "Call-led: C."}


def test_an_even_split_reads_from_the_call_side():
    assert _heads(A=5, B=-5)["title"] == "Calls lead in 1 of 2 symbols"


def test_headline_with_no_put_led_symbol():
    assert _heads(A=5, B=9)["detail"] == "No symbol is put-led."
    assert _heads(A=-5, B=-9)["detail"] == "No symbol is call-led."


def test_headline_names_five_then_counts():
    puts = {c: -i for i, c in enumerate("ABCDEF", 1)}
    calls = {c * 2: 5 for c in "GHIJKLMN"}
    assert _heads(**puts, **calls)["detail"] == "Put-led: F, E, D, C, B and A."
    assert _heads(**puts, Z=-9, **calls)["detail"] == "Put-led: Z, F, E, D, C and 2 more."


def test_headline_with_no_data():
    assert m.headline({}, BASKETS) == {"title": "No premium collected yet", "detail": ""}


def test_zero_net_counts_on_neither_side():
    points = {"A": line([5]), "B": line([0]), "C": [(at(9), 0.0, 0.0)]}
    assert m.headline(m.latest(points), ())["title"] == "Calls lead in 1 of 1 symbol"
    level = m.headline(m.latest({"B": line([0])}), ())
    assert level["title"] == "Calls and puts are level"


# ── the board and the split ──────────────────────────────────────────────────
GROUPS = [{"key": "a", "label": "First", "symbols": ["SPY", "XLRE", "QQQ"]},
          {"key": "b", "label": "Second", "symbols": ["XLK"]}]


def test_board_orders_by_skew_with_no_data_last():
    latest = m.latest({"SPY": line([-5]), "QQQ": line([30]), "XLK": line([1])})
    both = m.board(GROUPS, latest, ["SPY"], "all")
    assert [g["label"] for g in both] == ["First", "Second"]
    assert [r["symbol"] for r in both[0]["rows"]] == ["QQQ", "SPY", "XLRE"]
    assert [r["on"] for r in both[0]["rows"]] == [False, True, False]
    assert both[0]["rows"][2] == {"symbol": "XLRE", "skew": None, "net": None,
                                  "on": False, "has_data": False}
    assert [g["label"] for g in m.board(GROUPS, latest, [], "b")] == ["Second"]


def test_split_is_largest_premium_first():
    latest = m.latest({"SPY": line([20], total=10e6), "QQQ": line([-20], total=90e6),
                       "DIA": [(at(9), 0.0, 0.0)]})
    got = m.split(latest, ["SPY", "XLRE", "QQQ", "DIA"])
    assert [r["symbol"] for r in got] == ["QQQ", "SPY", "DIA"]
    assert got[0]["call_share"] == pytest.approx(40) and got[2]["call_share"] is None


# ── picking ──────────────────────────────────────────────────────────────────
def test_toggle_keeps_the_known_order():
    assert m.toggle(["QQQ"], "$SPX", KNOWN) == ["$SPX", "QQQ"]
    assert m.toggle(["$SPX", "QQQ"], "$SPX", KNOWN) == ["QQQ"]


def test_toggle_at_the_limit_is_a_no_op():
    full = KNOWN[:m.MAX_PLOTTED]
    assert m.toggle(full, KNOWN[-1], KNOWN) == full
    assert len(m.toggle(full, full[0], KNOWN)) == m.MAX_PLOTTED - 1


def test_the_limit_holds_the_largest_group():
    assert m.MAX_PLOTTED == max(len(g["symbols"]) for g in gamma.NET_PREM_GROUPS) == 11


@pytest.mark.parametrize("junk", ("NOPE", None, 4, {}, ["SPY"]))
def test_toggle_unknown_is_a_no_op(junk):
    assert m.toggle(["SPY"], junk, KNOWN) == ["SPY"]


# ── the axis and the thinning ────────────────────────────────────────────────
def test_thin_keeps_both_ends():
    pairs = [(i, i) for i in range(441)]
    got = m.thin(pairs)
    assert len(got) <= 90 and got[0] == (0, 0) and got[-1] == (440, 440)
    assert m.thin(pairs[:3]) == pairs[:3]


@pytest.mark.parametrize("lo,hi", [(-114.8, 1015), (3, 8), (-.03, .92), (0.01, 0.012),
                                   (-900, -20), (-4200, 100), (1, 9), (-2.4, 2.4)])
def test_dollar_axis_is_round_and_holds_zero(lo, hi):
    a, b, ticks = m.nice_axis(lo, hi, "dollars")
    assert a <= min(lo, 0) and b >= max(hi, 0) and 0 in ticks
    assert 5 <= len(ticks) <= 8
    step = ticks[1] - ticks[0]
    lead = step / 10 ** math.floor(math.log10(step) + 1e-9)
    assert min(abs(lead - q) for q in (1, 2, 2.5, 5, 10)) < 1e-6


def test_skew_axis_steps_by_25():
    assert m.nice_axis(-32, 99, "skew") == (-50, 100, [-50, -25, 0, 25, 50, 75, 100])
    assert m.nice_axis(3, 8, "skew") == (0, 25, [0, 25])


def test_an_empty_range_still_has_an_axis():
    for mode in ("skew", "dollars"):
        a, b, ticks = m.nice_axis(0, 0, mode)
        assert a <= 0 < b and 0 in ticks


# ── the close ────────────────────────────────────────────────────────────────
def test_close_is_noon_on_a_half_day():
    assert m.close_of(at(12, 54, HALF)) == at(12, 0, HALF)


def test_close_is_1500_on_a_full_day():
    assert m.close_of(at(9)) == at(15, 0)
    assert m.close_of(None) is None and m.close_of(float("nan")) is None


# ── changes of side ──────────────────────────────────────────────────────────
def pairs_of(skews, start=None):
    t0 = at(8, 31) if start is None else start
    return [(t0 + i * 60, s) for i, s in enumerate(skews)]


def test_opening_noise_is_not_a_side_change():
    noise = [100, 100, 100, 100, -100, -100, -100, -100]
    assert m.side_changes(pairs_of(noise + [20] * 40)) == []
    assert m.first_on_current_side(pairs_of(noise + [20] * 40)) is None


def test_a_flicker_is_not_a_side_change():
    assert m.side_changes(pairs_of([20] * 30 + [-1, -1] + [20] * 30)) == []


def test_a_settled_change_is_stamped_at_its_first_reading():
    got = m.side_changes(pairs_of([20] * 30 + [-1, -2, -3, -4]))
    assert got == [(at(9, 1), -1)]


def test_first_on_current_side_after_several_changes():
    skews = [20] * 30 + [-5] * 10 + [20] * 10 + [-5] * 10
    assert len(m.side_changes(pairs_of(skews))) == 3
    assert m.first_on_current_side(pairs_of(skews)) == at(9, 1)


def test_a_late_starters_first_minutes_are_ignored_too():
    late = pairs_of([100] * 5 + [-100] * 5 + [20] * 20, start=at(10, 30))
    assert m.side_changes(late) == []


# ── the spotlight ────────────────────────────────────────────────────────────
def test_spotlight_is_the_largest_move_in_skew():
    points = {"SPY": line([0] * 200 + [30] * 10), "QQQ": line([0] * 200 + [-40] * 10),
              "DIA": line([90] * 210)}
    assert m.spotlight(points, ["SPY", "QQQ", "DIA"]) == "QQQ"
    assert m.spotlight(points, ["SPY", "DIA"]) == "SPY"


def test_spotlight_measures_skew_not_dollars():
    points = {"$SPX": line([10] * 150 + [12] * 10, total=9e9),
              "XLB": line([10] * 150 + [40] * 10, total=1e5)}
    assert m.spotlight(points, ["$SPX", "XLB"]) == "XLB"


def test_spotlight_ignores_the_flat_hours_after_the_close():
    # Moves until noon on a half day, then noise: SPY moved 40 before the close,
    # QQQ only jumps after it.
    n = 210                                     # 08:31 to 12:00
    spy = line([i * 40 / n for i in range(n)] + [40] * 180, start=at(8, 31, HALF))
    qqq = line([5] * n + [80] * 180, start=at(8, 31, HALF))
    assert m.spotlight({"SPY": spy, "QQQ": qqq}, ["SPY", "QQQ"]) == "SPY"


def test_spotlight_does_not_hop_inside_the_margin():
    points = {"SPY": line([0] * 150 + [30] * 10), "QQQ": line([0] * 150 + [33] * 10)}
    assert m.spotlight(points, ["SPY", "QQQ"], previous="SPY") == "SPY"
    assert m.spotlight(points, ["SPY", "QQQ"]) == "QQQ"
    points["QQQ"] = line([0] * 150 + [36] * 10)
    assert m.spotlight(points, ["SPY", "QQQ"], previous="SPY") == "QQQ"


def test_spotlight_follows_when_the_symbol_is_removed():
    points = {"SPY": line([0, 30]), "QQQ": line([0, 33])}
    assert m.spotlight(points, ["SPY"], previous="QQQ") == "SPY"
    assert m.spotlight(points, [], previous="QQQ") is None
    assert m.spotlight({}, ["SPY"]) is None


# ── replay frames ────────────────────────────────────────────────────────────
def test_last_frame_is_the_latest_reading():
    points = {"SPY": line([5.123456] * 30 + [-7.654321]), "QQQ": line([9.87654321] * 31)}
    got, last = m.frames(points, ()), m.latest(points)
    for sym in points:
        assert got["board"][sym][-1] == [last[sym]["skew"], last[sym]["net"]]
    head = m.headline(last, ())
    assert got["heads"][-1][1:] == [head["title"], head["detail"]]
    assert got["t"][0] == at(8, 31) and got["t"][-1] == last["SPY"]["ts"]


def test_heads_change_only_when_the_words_do():
    got = m.frames({"SPY": line([5] * 20 + [-5] * 21)}, ())
    assert [h[1] for h in got["heads"]] == ["Calls lead in 1 of 1 symbol",
                                            "Puts lead in 1 of 1 symbol"]
    assert got["heads"][0][0] == 0 and got["heads"][1][0] == 10


def test_a_late_starter_is_absent_until_it_has_data():
    got = m.frames({"SPY": line([5] * 21), "XLRE": line([5] * 5, start=at(8, 47))}, ())
    assert got["board"]["XLRE"][0] is None and got["board"]["XLRE"][7] is None
    assert got["board"]["XLRE"][8] is not None


def test_frames_are_two_minutes_apart_and_rounded():
    got = m.frames({"SPY": line([12.3456789] * 60)}, ())
    assert got["t"][1] - got["t"][0] == 120
    assert got["board"]["SPY"][0] == [12.35, 12.35]
    assert m.frames({}, ()) == {"t": [], "board": {}, "heads": []}


# ── money ────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("value,text", [
    (1015.45, "+$1.02B"), (433.35, "+$433M"), (-18.18, "−$18.2M"), (.92, "+$920K"),
    (0, "$0"), (999.7, "+$1.00B"), (99.97, "+$100M"), (.9997, "+$1.0M"),
    (0.0000001, "$0"), (None, "—")])
def test_money(value, text):
    assert m.money(value) == text


def test_small_money_prints_in_thousands():
    assert m.money(.03) == "+$30K" and m.money(-.03) == "−$30K"
    assert m.money(.03, signed=False) == "$30K"


def test_axis_labels_carry_their_unit():
    assert [m.axis_label(v, "skew") for v in (75, 0, -25)] == ["+75%", "0", "−25%"]
    assert [m.axis_label(v, "dollars") for v in (500, 0, -.2, 1500, 2.5, 1000)] == [
        "$500M", "0", "−$200K", "$1.5B", "$2.5M", "$1B"]


def test_the_model_reads_its_limits_from_config(monkeypatch):
    """A value the operator tunes is READ, not merely equal to the default."""
    import importlib
    from pages.options import net_prem_config as cfg
    monkeypatch.setattr(cfg, "value", lambda section, key: {
        ("board", "max_plotted"): 3}.get((section, key), cfg.DEFAULTS[section][key]))
    try:
        assert importlib.reload(m).MAX_PLOTTED == 3
    finally:
        monkeypatch.undo()
        importlib.reload(m)
