"""The simulator, one rule per test, on charts small enough to check by hand.

Unless a test says otherwise the signal is on bar 0, the next open is 100, the
average true range is 2 and the entry is a pattern entry, so: fill 100.15 (15
basis points), stop 96.15 (2 x 2 below), risk 4.00, target 108.15 (2R).
"""
import numpy as np
import pandas as pd
import pytest

from research.patterns import rules as trade_rules
from research.patterns.rules import TradeRules
from research.patterns.simulate import LEDGER_COLUMNS, Entry, simulate

FLAT = (100.0, 101.0, 99.0, 100.0)                 # open, high, low, close
UP = "trend_up_quiet"
HOLD5 = TradeRules(5, False, 5.0, 5)               # fill 100.05, stop 96.05, risk 4.00


def tape(rows):
    return pd.DataFrame([r + (1000.0,) for r in rows],
                        columns=["open", "high", "low", "close", "volume"],
                        index=pd.bdate_range("2024-01-01", periods=len(rows), name="date"),
                        dtype=float)


def entry(f, pos=0, pattern="bull_flag", entry_ref=100.0, invalidation=97.0,
          measured_move=6.0, symbol="AAA", features=None):
    return Entry(date=f.index[pos], symbol=symbol, variant="v", pattern=pattern,
                 entry_ref=entry_ref, invalidation=invalidation,
                 measured_move=measured_move, features=features or {})


def run(f, cfg, entries=None, atr=2.0, regime=None, index=None, rules=None, **kw):
    rules = rules or trade_rules.for_pattern("bull_flag", cfg)
    entries = [entry(f)] if entries is None else entries
    atr = pd.Series(atr, index=f.index, dtype=float)
    regime = pd.Series(UP, index=f.index, dtype=object) if regime is None else regime
    ledger, skipped = simulate(entries, {"AAA": f, "BBB": f},
                               {s: pd.DataFrame({"atr": atr}) for s in ("AAA", "BBB")},
                               regime, f if index is None else index, cfg, rules=rules, **kw)
    assert len(ledger) + len(skipped) == len(entries), "every entry is accounted for"
    return ledger, skipped


def one(*args, **kw):
    ledger, skipped = run(*args, **kw)
    assert len(ledger) == 1, skipped
    return ledger.iloc[0]


def test_fills_next_open_with_breakout_slippage_and_sizes_by_risk(cfg):
    f = tape([FLAT] * 5)
    t = one(f, cfg)
    assert t["signal_date"] == f.index[0] and t["entry_date"] == f.index[1]
    assert t["entry_price"] == pytest.approx(100.15)
    assert t["stop"] == pytest.approx(96.15) and t["target"] == pytest.approx(108.15)
    assert t["shares"] == pytest.approx(500 / 4)
    assert t["regime_at_entry"] == UP and t["stop_mode"] == "atr"


def test_an_entry_with_no_pattern_pays_the_normal_slippage(cfg):
    f = tape([FLAT] * 5)
    t = one(f, cfg, [entry(f, pattern=None, invalidation=None, measured_move=None)])
    assert t["entry_price"] == pytest.approx(100.05)


def test_a_stop_exits_at_the_stop_less_slippage(cfg):
    f = tape([FLAT, FLAT, (99.0, 99.5, 95.0, 98.0), FLAT])
    t = one(f, cfg)
    assert (t["exit_reason"], t["bars_held"]) == ("stop", 2)
    assert t["exit_date"] == f.index[2]
    assert t["exit_price"] == pytest.approx(96.15 * 0.9995)
    assert t["r_net"] == pytest.approx((96.15 * 0.9995 - 100.15) / 4)
    assert t["ret"] == pytest.approx(96.15 * 0.9995 / 100.15 - 1)


def test_a_bar_touching_stop_and_target_is_a_stop(cfg):
    f = tape([FLAT, FLAT, (100.0, 120.0, 90.0, 110.0), FLAT])
    assert one(f, cfg)["exit_reason"] == "stop"


def test_the_stop_works_on_the_entry_bar_itself(cfg):
    f = tape([FLAT, (100.0, 101.0, 95.0, 100.0), FLAT])
    t = one(f, cfg)
    assert (t["exit_reason"], t["bars_held"]) == ("stop", 1)


def test_a_gap_through_the_stop_fills_at_the_open(cfg):
    f = tape([FLAT, FLAT, (90.0, 92.0, 89.0, 91.0), FLAT])
    t = one(f, cfg)
    assert t["exit_reason"] == "stop"
    assert t["exit_price"] == pytest.approx(90.0 * 0.9995)


def test_target_hit_returns_about_two_r_gross_and_less_net(cfg):
    f = tape([FLAT, FLAT, (101.0, 109.0, 100.0, 108.0), FLAT])
    t = one(f, cfg)
    assert t["exit_reason"] == "target"
    assert t["r_gross"] == pytest.approx((108.15 - 100.0) / 4)
    assert t["r_net"] == pytest.approx((108.15 * 0.9995 - 100.15) / 4)
    assert t["r_net"] < t["r_gross"]


def test_commission_is_charged_both_sides(cfg):
    f = tape([FLAT, FLAT, (101.0, 109.0, 100.0, 108.0), FLAT])
    free = one(f, cfg)["r_net"]
    cfg["costs"]["commission_per_share"] = 0.02
    assert one(f, cfg)["r_net"] == pytest.approx(free - 0.04 / 4)


@pytest.mark.parametrize("label, bars", [(UP, 20), ("range", 10)])
def test_time_limit_exits_at_the_close_of_bar_n_by_entry_regime(cfg, label, bars):
    f = tape([FLAT] * 30)
    t = one(f, cfg, regime=pd.Series(label, index=f.index, dtype=object))
    assert (t["exit_reason"], t["bars_held"]) == ("time", bars)
    assert t["exit_date"] == f.index[bars]
    assert t["exit_price"] == pytest.approx(100.0 * 0.9995)


def test_data_that_ends_first_exits_at_the_last_close(cfg):
    f = tape([FLAT] * 5)
    t = one(f, cfg)
    assert t["exit_reason"] == "end_of_data" and t["exit_date"] == f.index[-1]


def test_pattern_stop_mode_uses_the_invalidation_level(cfg):
    f = tape([FLAT] * 5)
    t = one(f, cfg, stop_mode="pattern")
    assert t["stop"] == 97.0 and t["stop_mode"] == "pattern"
    assert t["shares"] == pytest.approx(500 / 3.15)
    # An entry with no pattern has no such level: it falls back, and says so.
    t = one(f, cfg, [entry(f, pattern=None, invalidation=None)], stop_mode="pattern")
    assert t["stop"] == pytest.approx(96.05) and t["stop_mode"] == "atr"


def test_measured_move_target_mode(cfg):
    f = tape([FLAT] * 5)
    t = one(f, cfg, target_mode="measured_move")
    assert t["target"] == pytest.approx(106.15) and t["target_mode"] == "measured_move"


def test_a_fixed_hold_sells_at_the_fifth_close(cfg):
    f = tape([FLAT] * 9)
    t = one(f, cfg, rules=HOLD5)
    assert (t["exit_reason"], t["bars_held"]) == ("time", 5)
    assert t["exit_date"] == f.index[5]
    assert t["r_net"] == pytest.approx((99.95 - 100.05) / 4)
    assert t["target_mode"] == "none" and np.isnan(t["target"])


def test_without_a_target_a_high_price_sells_nothing(cfg):
    spike = (100.0, 500.0, 99.0, 100.0)
    assert one(tape([FLAT, FLAT, spike] + [FLAT] * 6), cfg, rules=HOLD5)["bars_held"] == 5


@pytest.mark.parametrize("bar, out", [((99.0, 99.5, 95.0, 98.0), 96.05),
                                      ((90.0, 91.0, 89.0, 90.0), 90.0)])
def test_a_fixed_hold_still_stops_and_a_gap_fills_at_the_open(cfg, bar, out):
    t = one(tape([FLAT, FLAT, bar] + [FLAT] * 6), cfg, rules=HOLD5)
    assert t["exit_reason"] == "stop" and t["exit_price"] == pytest.approx(out * 0.9995)


def test_the_average_exit_leaves_at_the_first_close_above_it(cfg):
    f = tape([(c, c + 1, c - 1, c) for c in (100.0, 98.0, 97.0, 99.0, 99.0, 99.0)])
    t = one(f, cfg, rules=TradeRules(10, False, 5.0, 5, exit_ma=2))
    assert (t["exit_reason"], t["bars_held"]) == ("average", 3)     # 99 against 98
    assert t["exit_price"] == pytest.approx(99.0 * 0.9995)


def test_a_close_equal_to_the_average_is_not_above_it(cfg):
    t = one(tape([FLAT] * 15), cfg, rules=TradeRules(10, False, 5.0, 5, exit_ma=2))
    assert (t["exit_reason"], t["bars_held"]) == ("time", 10)


def flipped(f):
    r = pd.Series(UP, index=f.index, dtype=object)
    r.iloc[3:] = "range"
    return r


def test_flip_hold_keeps_the_trade_and_its_time_limit(cfg):
    f = tape([FLAT] * 30)
    t = one(f, cfg, regime=flipped(f))
    assert (t["exit_reason"], t["bars_held"]) == ("time", 20)


def test_flip_exit_leaves_at_the_next_open(cfg):
    cfg["flip"]["action"] = "exit"
    f = tape([FLAT] * 4 + [(101.0, 102.0, 100.0, 101.5)] + [FLAT] * 5)
    t = one(f, cfg, regime=flipped(f))
    assert t["exit_reason"] == "flip" and t["exit_date"] == f.index[4]
    assert t["exit_price"] == pytest.approx(101.0 * 0.9995)


def test_flip_tighten_raises_the_stop_from_the_next_bar_and_never_lowers_it(cfg):
    cfg["flip"]["action"] = "tighten_stop"
    # Flip at bar 3's close of 104: the stop becomes 104 - 1.5 x 2 = 101. Bar 3's
    # own low of 99 must not trigger it; bar 4's low of 100.5 does.
    f = tape([FLAT] * 3 + [(102.0, 104.5, 99.0, 104.0), (103.0, 104.0, 100.5, 102.0)]
             + [FLAT] * 3)
    t = one(f, cfg, regime=flipped(f))
    assert t["exit_reason"] == "stop" and t["exit_date"] == f.index[4]
    assert t["exit_price"] == pytest.approx(101.0 * 0.9995)
    assert t["stop"] == pytest.approx(96.15), "the ledger keeps the stop risk was sized on"
    # A lower close would put it at 94, below the stop: it stays where it was.
    cfg["flip"]["tighten_atr"] = 3.0
    f = tape([FLAT] * 4 + [(100.0, 100.0, 95.5, 99.0)] + [FLAT] * 3)
    assert one(f, cfg, regime=flipped(f))["exit_price"] == pytest.approx(96.15 * 0.9995)


def test_index_return_and_excess_are_matched_to_the_window(cfg):
    f = tape([FLAT, FLAT, (101.0, 109.0, 100.0, 108.0), FLAT])
    index = tape([(400.0,) * 4, (400.0, 404.0, 400.0, 402.0), (402.0, 412.0, 402.0, 410.0),
                  (410.0,) * 4])
    t = one(f, cfg, index=index)
    assert t["index_ret"] == pytest.approx(410 / 400 - 1)        # open in, close out
    assert t["excess_ret"] == pytest.approx(t["ret"] - t["index_ret"])
    # A stock that left at its open is matched with the index's open that day.
    gap = tape([FLAT, FLAT, (90.0, 92.0, 89.0, 91.0), FLAT])
    assert one(gap, cfg, index=index)["index_ret"] == pytest.approx(402 / 400 - 1)


def test_one_open_trade_per_symbol(cfg):
    f = tape([FLAT, FLAT, FLAT, (101.0, 109.0, 100.0, 108.0)] + [FLAT] * 4)
    entries = [entry(f, 0), entry(f, 1), entry(f, 3), entry(f, 4), entry(f, 1, symbol="BBB")]
    ledger, skipped = run(f, cfg, entries)
    # The first AAA trade leaves on bar 3, so a signal on bar 1 or 3 is too early.
    assert list(zip(ledger["symbol"], ledger["signal_date"])) == [
        ("AAA", f.index[0]), ("BBB", f.index[1]), ("AAA", f.index[4])]
    assert skipped["reason"].tolist() == ["already_open"] * 2
    ledger, skipped = run(f, cfg, entries, one_per_symbol=False)
    assert len(ledger) == 5 and len(skipped) == 0


def test_ledger_columns_and_sort_order(cfg):
    f = tape([FLAT] * 8)
    feats = {"trend_atr": 2.0, "pat_retrace": 0.3}
    ledger, _ = run(f, cfg, [entry(f, 2, features=feats), entry(f, 0, symbol="BBB"),
                             entry(f, 0, features=feats)])
    assert len(LEDGER_COLUMNS) == 21
    assert list(ledger.columns) == [*LEDGER_COLUMNS, "pat_retrace", "trend_atr"]
    assert ledger["symbol"].tolist() == ["AAA", "BBB"]
    assert ledger.index.tolist() == [0, 1]


def test_no_entries_gives_an_empty_ledger_with_its_columns(cfg):
    ledger, skipped = run(tape([FLAT] * 3), cfg, [])
    assert list(ledger.columns) == list(LEDGER_COLUMNS) and len(ledger) == 0
    assert list(skipped.columns) == ["variant", "symbol", "signal_date", "reason"]


SKIPS = {
    "signal_on_last_bar": ("no_next_bar", dict(pos=4), {}),
    "regime_nan": ("no_regime", {}, dict(regime=np.nan)),
    "atr_nan": ("no_atr", {}, dict(atr=np.nan)),
    "gap_up_three_atr": ("gap_too_large", dict(entry_ref=94.0), {}),
    "invalidation_above_open": ("open_below_stop", dict(invalidation=101.0),
                                dict(stop_mode="pattern")),
    "atr_zero": ("no_atr", {}, dict(atr=0.0)),
}


@pytest.mark.parametrize("case", SKIPS)
def test_skips_are_recorded_with_a_reason(cfg, case):
    reason, ekw, rkw = SKIPS[case]
    f = tape([FLAT] * 5)
    if "regime" in rkw:
        rkw = {"regime": pd.Series(rkw["regime"], index=f.index, dtype=object)}
    ledger, skipped = run(f, cfg, [entry(f, **ekw)], **rkw)
    assert len(ledger) == 0
    assert skipped.iloc[0].to_dict() == {"variant": "v", "symbol": "AAA",
                                         "signal_date": f.index[ekw.get("pos", 0)],
                                         "reason": reason}


# ── selling short ───────────────────────────────────────────────────────────────────
# Sold at 100 less 5 basis points: fill 99.95, stop 103.95 (2 x 2 above), risk 4.00.
SHORT3 = TradeRules(3, False, 5.0, 5, side=-1)


def short(rows, cfg, rules=SHORT3, invalidation=103.0, **kw):
    f = tape(rows)
    return one(f, cfg, [entry(f, invalidation=invalidation)], rules=rules, **kw)


def down_to(price):
    return [FLAT, FLAT, (99.0, 100.0, 96.0, 97.0), (96.0, 97.0, 94.0, price), FLAT]


def test_a_short_by_hand(cfg):
    f = tape(down_to(95.0))
    index = f.assign(open=50.0, close=51.0)
    t = one(f, cfg, [entry(f, invalidation=103.0)], rules=SHORT3, index=index)
    assert t["entry_price"] == pytest.approx(99.95) and t["stop"] == pytest.approx(103.95)
    assert t["exit_price"] == pytest.approx(95.0475)
    assert (t["exit_reason"], t["bars_held"], t["shares"]) == ("time", 3, pytest.approx(125))
    assert t["r_net"] == pytest.approx(1.225625) and t["r_gross"] == pytest.approx(1.25)
    assert t["ret"] == pytest.approx(0.0490495248)
    assert t["index_ret"] == pytest.approx(-0.02)
    assert t["excess_ret"] == pytest.approx(0.0690495248)


def test_a_short_is_stopped_by_a_high_and_by_no_low(cfg):
    t = short([FLAT, FLAT, (100.0, 104.0, 99.0, 100.0), FLAT], cfg)
    assert (t["exit_reason"], t["bars_held"]) == ("stop", 2)
    assert t["exit_price"] == pytest.approx(103.95 * 1.0005) and t["r_net"] < -1
    assert short([FLAT, FLAT, (100.0, 103.9, 60.0, 100.0), FLAT], cfg)["exit_reason"] == "time"


def test_a_gap_up_through_a_short_s_stop_loses_more_than_one_r(cfg):
    t = short([FLAT, FLAT, (108.0, 109.0, 107.0, 108.0), FLAT], cfg)
    assert t["exit_price"] == pytest.approx(108.0 * 1.0005)
    assert t["r_net"] == pytest.approx((99.95 - 108.054) / 4)


def test_a_short_skips_an_open_past_its_stop_or_a_chase_too_far_down(cfg):
    cfg["stop"]["mode"] = "pattern"
    f = tape([FLAT, (103.5, 104.0, 103.0, 103.5), FLAT])
    assert run(f, cfg, [entry(f, invalidation=103.0)], rules=SHORT3)[1]["reason"].tolist() == [
        "open_above_stop"]
    cfg["stop"]["mode"] = "atr"
    for opened, taken in ((97.9, 0), (98.1, 1)):           # one ATR below the close is 98
        f = tape([FLAT, (opened, 99.0, 97.0, 98.0), FLAT])
        ledger, skipped = run(f, cfg, [entry(f)], rules=SHORT3)
        assert len(ledger) == taken
        assert skipped["reason"].tolist() == ([] if taken else ["gap_too_large"])


def test_a_short_s_target_is_below_and_the_stop_comes_first(cfg):
    two_r = TradeRules(None, True, 5.0, 5, side=-1)
    t = short([FLAT, FLAT, (99.0, 100.0, 91.0, 92.0), FLAT], cfg, two_r)
    assert (t["exit_reason"], t["target"]) == ("target", pytest.approx(91.95))
    assert t["exit_price"] == pytest.approx(91.95 * 1.0005)
    assert short([FLAT, FLAT, (99.0, 110.0, 80.0, 92.0)], cfg, two_r)["exit_reason"] == "stop"
    t = short([FLAT, FLAT, (99.0, 100.0, 93.0, 94.0)], cfg, two_r, target_mode="measured_move")
    assert t["target"] == pytest.approx(99.95 - 6)


def test_a_short_leaves_at_the_first_close_below_its_average(cfg):
    rules = TradeRules(10, False, 5.0, 5, exit_ma=2, side=-1)
    t = short([(c, c + 1, c - 1, c) for c in (100.0, 102.0, 103.0, 101.0, 101.0)], cfg, rules)
    assert (t["exit_reason"], t["bars_held"]) == ("average", 3)


def test_a_short_s_tightened_stop_only_comes_down(cfg):
    cfg["flip"]["action"] = "tighten_stop"
    rules = TradeRules(20, False, 5.0, 5, side=-1)
    # A close of 96 puts it at 96 + 1.5 x 2 = 99; the next bar's 99.5 is through it.
    f = tape([FLAT] * 3 + [(98.0, 100.9, 95.5, 96.0), (97.0, 99.5, 96.0, 98.0)] + [FLAT] * 3)
    t = one(f, cfg, [entry(f)], rules=rules, regime=flipped(f))
    assert t["exit_date"] == f.index[4] and t["exit_price"] == pytest.approx(99.0 * 1.0005)
    cfg["flip"]["tighten_atr"] = 3.0                       # 106 would loosen it
    f = tape([FLAT] * 4 + [(100.0, 104.5, 100.0, 101.0)] + [FLAT] * 3)
    t = one(f, cfg, [entry(f)], rules=rules, regime=flipped(f))
    assert t["exit_price"] == pytest.approx(103.95 * 1.0005)


def test_commission_is_charged_on_both_sides_of_a_short(cfg):
    free = short(down_to(95.0), cfg)["r_net"]
    cfg["costs"]["commission_per_share"] = 0.02
    assert short(down_to(95.0), cfg)["r_net"] == pytest.approx(free - 0.04 / 4)


@pytest.mark.parametrize("target", [True, False])
def test_a_short_is_the_mirror_of_a_long(make_bars, cfg, target):
    """The same tape bought, and the tape reflected about 100 sold short, end alike."""
    cfg["costs"].update(slippage_bps=0.0)
    f = make_bars(900, seed=3, vol=0.004, drift=0.0)
    g = f.assign(open=200 - f["open"], close=200 - f["close"],
                 high=200 - f["low"], low=200 - f["high"])
    out = []
    for frame, side in ((f, 1), (g, -1)):
        out.append(run(frame, cfg, [
            entry(frame, p, entry_ref=frame["close"].iloc[p]) for p in range(0, 800, 4)],
            atr=0.8, one_per_symbol=False,
            rules=TradeRules(None if target else 8, target, 0.0, 5, side=side))[0])
    long, sold = out
    assert len(long) > 150 and long["exit_reason"].nunique() >= 2
    for same in ("entry_date", "exit_date", "exit_reason", "bars_held"):
        assert long[same].tolist() == sold[same].tolist()
    assert sold["r_gross"].to_numpy() == pytest.approx(long["r_gross"].to_numpy())


@pytest.mark.parametrize("asked, paid", [(None, 5.0), (15.0, 15.0)])
def test_a_comparison_trade_pays_what_its_rules_say(cfg, asked, paid):
    f = tape([FLAT] * 5)
    rules = TradeRules(3, False, 15.0, 5, control_slippage_bps=asked)
    t = one(f, cfg, [entry(f, pattern=None, invalidation=None, measured_move=None)],
            rules=rules)
    assert t["entry_price"] == pytest.approx(100 * (1 + paid / 10000))
