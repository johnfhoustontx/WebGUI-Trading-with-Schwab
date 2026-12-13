"""The four ablation variants and the matched control."""
from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from research.patterns import variants
from research.patterns.rules import TradeRules, for_pattern
from research.patterns.signals import Signal

UP, RANGE = "trend_up_quiet", "range"
HOLD5 = TradeRules(5, False, 5.0, 5)


def tape(n, start="2024-01-01", price=100.0):
    return pd.DataFrame({"open": price, "high": price + 1, "low": price - 1,
                         "close": price, "volume": 1000.0},
                        index=pd.bdate_range(start, periods=n, name="date"))


def trend_frame(f, aligned):
    out = pd.DataFrame({"rs_spy": 0.1, "atr": 2.0}, index=f.index)
    out["aligned_long"] = np.asarray(aligned, dtype=bool)
    out["close"] = f["close"]
    return out.drop(columns="close")


def signal(f, pos, symbol="AAA"):
    return Signal(f.index[pos], symbol, "bull_flag", "continuation", "long",
                  100.0, 97.0, 6.0, {"retrace": 0.3})


def labels(f, value=UP):
    return pd.Series(value, index=f.index, dtype=object)


def build(variant, f, aligned, sigs, regime, cfg):
    return variants.entries_for(variant, {"AAA": sigs}, {"AAA": trend_frame(f, aligned)},
                                regime, {"AAA": f}, cfg, for_pattern("bull_flag", cfg))


def falling(f, days):
    """Trend features of a stock that is in the falling trend on ``days`` (1 or 0)."""
    days = np.asarray(days, dtype=float)
    return trend_frame(f, 1 - days).assign(above_50=1 - days, stack_up=1 - days,
                                           rs_spy=np.where(days == 1, -0.1, 0.1))


def test_trend_only_enters_on_the_flip_to_aligned_not_every_aligned_day(cfg):
    f = tape(8)
    got = build("trend_only", f, [1, 0, 0, 1, 1, 0, 1, 1], [], labels(f), cfg)
    # Bar 0 is aligned with no bar before it, so it is not a flip.
    assert [e.date for e in got] == [f.index[3], f.index[6]]
    assert {(e.pattern, e.invalidation, e.measured_move) for e in got} == {(None, None, None)}
    assert got[0].entry_ref == 100.0 and got[0].variant == "trend_only"


def test_regime_trend_drops_flips_outside_the_allowed_regimes(cfg):
    f = tape(8)
    r = labels(f)
    r.iloc[3] = RANGE
    got = build("regime_trend", f, [0, 0, 0, 1, 1, 0, 1, 1], [], r, cfg)
    assert [e.date for e in got] == [f.index[6]]


def test_all_three_keeps_only_gated_signals_and_pattern_only_keeps_all(cfg):
    f = tape(8)
    r = labels(f)
    r.iloc[6] = RANGE
    r.iloc[7] = np.nan
    sigs = [signal(f, i) for i in (2, 4, 6, 7)]
    aligned = [0, 0, 0, 1, 1, 1, 1, 1]
    assert len(build("pattern_only", f, aligned, sigs, r, cfg)) == 4
    got = build("all_three", f, aligned, sigs, r, cfg)
    assert [e.date for e in got] == [f.index[4]]
    assert got[0].pattern == "bull_flag" and got[0].invalidation == 97.0


def test_entry_features_carry_both_prefixes(cfg):
    f = tape(4)
    got = build("pattern_only", f, [1] * 4, [signal(f, 2)], labels(f), cfg)[0]
    assert got.features == {"trend_rs_spy": 0.1, "trend_atr": 2.0,
                            "trend_aligned_long": True, "pat_retrace": 0.3}


STOCKS = ("AAA", "BBB", "CCC", "DDD", "EEE")


@pytest.fixture
def market(cfg):
    """Five aligned stocks; AAA's flag fires on bar 20. ATRs of 2, 3, 2.1, 9, 2.5
    on a price of 100, so the nearest to AAA are CCC, EEE, BBB, then DDD."""
    f = tape(60)
    trends = {s: trend_frame(f, [1] * 60).assign(atr=a)
              for s, a in zip(STOCKS, (2.0, 3.0, 2.1, 9.0, 2.5))}
    return dict(bars={s: f for s in STOCKS}, trend_by_symbol=trends,
                signals_by_symbol={s: [] for s in STOCKS} | {"AAA": [signal(f, 20)]},
                cfg=cfg, rules=for_pattern("bull_flag", cfg))


def pool(market, pos=20, symbol="AAA"):
    table = variants.control_table(**market)
    return variants.control_pool(symbol, market["bars"][symbol].index[pos], table,
                                 market["trend_by_symbol"], market["bars"], market["cfg"])


def test_the_pool_is_other_stocks_nearest_in_atr_percent(market):
    assert pool(market) == ["CCC", "EEE", "BBB", "DDD"]
    market["cfg"]["control"]["nearest"] = 2
    assert pool(market) == ["CCC", "EEE"]


def test_the_pool_compares_atr_as_a_percent_of_price(market):
    market["bars"]["DDD"] = tape(60, price=450.0)          # 9 on 450 is 2%, like AAA
    assert pool(market)[0] == "DDD"


def test_the_pool_needs_the_trend_and_a_bar_on_the_date(market):
    f = market["bars"]["AAA"]
    market["trend_by_symbol"]["CCC"].loc[f.index[20], "aligned_long"] = False
    market["bars"]["EEE"] = f.drop(f.index[20])
    market["trend_by_symbol"]["EEE"] = market["trend_by_symbol"]["EEE"].drop(f.index[20])
    assert pool(market) == ["BBB", "DDD"]


@pytest.mark.parametrize("quiet", [10, 5])
@pytest.mark.parametrize("ago, left_in", [("quiet", False), (1, False), (0, False),
                                          ("quiet+1", True), (-1, True), (-5, True)])
def test_only_a_trigger_that_day_or_in_the_quiet_bars_before_it_rules_a_stock_out(
        market, quiet, ago, left_in):
    # A trigger still to come is not known yet, so it stays in.
    market["rules"] = replace(market["rules"], quiet_bars=quiet)
    fired = 20 - {"quiet": quiet, "quiet+1": quiet + 1}.get(ago, ago)
    market["signals_by_symbol"]["CCC"] = [signal(market["bars"]["CCC"], fired, "CCC")]
    assert ("CCC" in pool(market)) is left_in


def test_the_pool_uses_nothing_after_the_signal_date(cfg):
    """The same pool from data that ends on the date as from the whole history."""
    from research.patterns import signals, trend
    from tests.research.patterns.conftest import bars_frame
    cfg["bull_flag"].update(pole_min_pct=5.0, max_retrace=0.9)
    full = {f"S{i}": bars_frame(700, seed=i, drift=0.002, vol=0.02) for i in range(8)}
    index = bars_frame(700, seed=99)["close"]

    def pools(end, at):
        bars = {s: f.loc[:end] for s, f in full.items()}
        trends = {s: trend.features(f, index.loc[:end], None, cfg["trend"])
                  for s, f in bars.items()}
        found = {s: signals.detect("bull_flag", s, f, cfg) for s, f in bars.items()}
        table = variants.control_table(bars, trends, found, for_pattern("bull_flag", cfg), cfg)
        return {s: variants.control_pool(s, at, table, trends, bars, cfg) for s in bars}
    dates = full["S0"].index
    seen = [pools(dates[i], dates[i]) for i in range(300, 690, 30)]
    assert seen == [pools(dates[-1], dates[i]) for i in range(300, 690, 30)]
    assert any(p for day in seen for p in day.values()), "some pools must not be empty"


def trade(f, i, j, symbol="AAA"):
    return pd.Series({"symbol": symbol, "signal_date": f.index[i], "exit_date": f.index[j]})


@pytest.fixture
def control_inputs(make_bars, cfg):
    bars = {f"S{i}": make_bars(400, seed=i, vol=0.02) for i in range(8)}
    f = bars["S0"]
    trends = {s: trend_frame(b, [1] * 400) for s, b in bars.items()}
    cfg["control"]["draws"] = 25
    return dict(ledger=pd.DataFrame([trade(f, p, p + 9, "S0") for p in (100, 200, 300)]),
                bars=bars, trend_by_symbol=trends, regime=labels(f),
                signals_by_symbol={s: [] for s in bars} | {
                    "S0": [signal(f, p, "S0") for p in (100, 200, 300)]},
                index_frame=f, cfg=cfg, rules=for_pattern("bull_flag", cfg))


def test_control_sets_are_reproducible_and_sized(control_inputs):
    one, matched = variants.control_sets(**control_inputs)
    again, _ = variants.control_sets(**control_inputs)
    pd.testing.assert_frame_equal(one, again)
    assert list(one.columns) == ["draw", "n", "mean_r_net", "mean_excess_ret", "unmatched"]
    assert len(one) == 25 and (one["n"] == 3).all() and (one["unmatched"] == 0).all()
    assert matched.tolist() == [True] * 3
    assert one["mean_r_net"].nunique() > 20, "the draws must differ from each other"
    control_inputs["cfg"]["control"]["seed"] = 1
    assert not one.equals(variants.control_sets(**control_inputs)[0])


def spied(control_inputs, monkeypatch):
    seen = {}
    real = variants.simulate

    def spy(entries, *args, **kw):
        ledger, skipped = real(entries, *args, **kw)
        seen.update(ledger=ledger, kw=kw)
        return ledger, skipped
    monkeypatch.setattr(variants, "simulate", spy)
    return variants.control_sets(**control_inputs), seen


def test_control_trades_share_the_date_the_atr_stop_and_the_plain_slippage(
        control_inputs, monkeypatch):
    control_inputs["cfg"]["stop"]["mode"] = "pattern"
    _, seen = spied(control_inputs, monkeypatch)
    led = seen["ledger"]
    assert (led["stop_mode"] == "atr").all() and seen["kw"]["one_per_symbol"] is False
    assert set(led["signal_date"]) == set(control_inputs["ledger"]["signal_date"])
    assert set(led["symbol"]) == set(control_inputs["bars"]) - {"S0"}
    opens = [control_inputs["bars"][s].at[d, "open"]
             for s, d in zip(led["symbol"], led["entry_date"])]
    assert led["entry_price"].to_numpy() == pytest.approx(np.array(opens) * 1.0005)


def test_control_trades_are_held_like_the_pattern(control_inputs, monkeypatch):
    control_inputs["rules"] = HOLD5
    _, seen = spied(control_inputs, monkeypatch)
    assert seen["ledger"]["bars_held"].max() == 5
    assert set(seen["ledger"]["exit_reason"]) <= {"time", "stop"}


def test_control_trades_are_sold_short_when_the_pattern_is(control_inputs, monkeypatch):
    control_inputs["rules"] = replace(HOLD5, side=-1)
    _, seen = spied(control_inputs, monkeypatch)
    assert len(seen["ledger"]) > 0
    assert (seen["ledger"]["stop"] > seen["ledger"]["entry_price"]).all()


def test_a_trade_with_too_few_matches_is_left_out_of_both_sides(control_inputs):
    f = control_inputs["bars"]["S0"]
    for s in ("S1", "S2", "S3"):                          # 7 others, less 3, is under 5
        control_inputs["trend_by_symbol"][s].loc[f.index[200], "aligned_long"] = False
    out, matched = variants.control_sets(**control_inputs)
    assert matched.tolist() == [True, False, True]
    assert (out["n"] == 2).all() and (out["unmatched"] == 1).all()


def test_a_stock_that_cannot_fill_is_not_a_match(control_inputs):
    f = control_inputs["bars"]["S0"]
    for s in ("S1", "S2", "S3"):                          # opens far above the close
        control_inputs["bars"][s].loc[f.index[201], ["open", "high"]] *= 2.0
    _, matched = variants.control_sets(**control_inputs)
    assert matched.tolist() == [True, False, True]


def test_no_matches_at_all_gives_no_reading(control_inputs):
    for t in control_inputs["trend_by_symbol"].values():
        t["aligned_long"] = False
    out, matched = variants.control_sets(**control_inputs)
    assert not matched.any() and len(out) == 25
    assert (out["n"] == 0).all() and out["mean_r_net"].isna().all()


def test_a_dipping_stock_is_never_a_control(cfg):
    """On walks with real signals: quiet that day and for the five sessions before."""
    from research.patterns import signals, trend
    from tests.research.patterns.conftest import bars_frame
    how = for_pattern("pullback", cfg)
    bars = {f"S{i}": bars_frame(700, seed=i, drift=0.002, vol=0.015) for i in range(8)}
    index = bars_frame(700, seed=99)["close"]
    trends = {s: trend.features(f, index, None, cfg["trend"]) for s, f in bars.items()}
    found = {s: signals.detect("pullback", s, f, cfg) for s, f in bars.items()}
    table = variants.control_table(bars, trends, found, how, cfg)
    everyone = variants.control_table(bars, trends, {s: [] for s in bars}, how, cfg)
    dates, left_out = bars["S0"].index, 0
    fired = {s: {dates.get_loc(x.date) for x in sigs} for s, sigs in found.items()}
    for pos in range(260, 690):
        for s in table.columns[table.loc[dates[pos]].notna()]:
            assert not fired[s] & set(range(pos - 5, pos + 1)), (s, pos)
        left_out += int(everyone.iloc[pos].notna().sum() - table.iloc[pos].notna().sum())
    assert left_out > 50 and table.iloc[260:690].notna().any(axis=1).sum() > 200


def test_a_second_dip_while_held_is_skipped_but_still_bars_the_stock(market):
    cfg, f = market["cfg"], market["bars"]["CCC"]
    market["rules"] = for_pattern("pullback", cfg)
    sigs = [signal(f, 20, "CCC"), signal(f, 22, "CCC")]
    market["signals_by_symbol"] = {s: [] for s in STOCKS} | {"CCC": sigs}
    entries = variants.entries_for("all_three", {"CCC": sigs}, {
        "CCC": market["trend_by_symbol"]["CCC"]}, labels(f), {"CCC": f}, cfg, market["rules"])
    ledger, skipped = variants.simulate(entries, market["bars"], market["trend_by_symbol"],
                                        labels(f), f, cfg, rules=market["rules"])
    assert len(ledger) == 1 and skipped["reason"].tolist() == ["already_open"]
    assert "CCC" not in pool(market, 27) and "CCC" in pool(market, 28)


# ── the double bottom: a falling trend, any market label, and a control that turned ──
def built(variant, f, days, sigs, regime, cfg):
    return variants.entries_for(variant, {"AAA": sigs}, {"AAA": falling(f, days)}, regime,
                                {"AAA": f}, cfg, for_pattern("double_bottom", cfg))


def test_a_double_bottom_trades_only_in_the_falling_trend_and_under_any_label(cfg):
    f = tape(8)
    r = pd.Series([UP, RANGE, "trend_down", "trend_up_volatile"] * 2, index=f.index, dtype=object)
    sigs = [signal(f, i) for i in range(8)]
    got = built("all_three", f, [0, 0, 1, 1, 1, 1, 0, 0], sigs, r, cfg)
    assert [e.date for e in got] == list(f.index[2:6])


def test_trend_only_enters_when_the_pattern_s_own_trend_begins(cfg):
    f = tape(8)
    for variant in ("trend_only", "regime_trend"):
        got = built(variant, f, [0, 0, 1, 1, 0, 1, 1, 0], [], labels(f, RANGE), cfg)
        assert [e.date for e in got] == [f.index[2], f.index[5]]


@pytest.fixture
def turned(market):
    """The same market, falling, under the double bottom's rules. Every stock turned on
    bar 20, and AAA's turn was a double bottom."""
    f = market["bars"]["AAA"]
    market["rules"] = for_pattern("double_bottom", market["cfg"])
    for s, t in market["trend_by_symbol"].items():
        market["trend_by_symbol"][s] = falling(f, [1] * 60).assign(atr=t["atr"])
    market["turns"] = {s: [f.index[20]] for s in STOCKS}
    return market


@pytest.mark.parametrize("ago, left_in", [(0, True), (5, True), (6, False), (-1, False)])
def test_a_control_must_have_turned_in_the_last_five_sessions(turned, ago, left_in):
    f = turned["bars"]["AAA"]
    assert pool(turned) == ["CCC", "EEE", "BBB", "DDD"]
    turned["turns"]["CCC"] = [f.index[20 - ago]]
    assert ("CCC" in pool(turned)) is left_in
    turned["turns"]["CCC"] = []
    assert "CCC" not in pool(turned)


@pytest.mark.parametrize("ago, left_in", [(0, False), (5, False), (6, True)])
def test_a_stock_with_its_own_double_bottom_is_never_a_control(turned, ago, left_in):
    turned["signals_by_symbol"]["CCC"] = [signal(turned["bars"]["CCC"], 20 - ago, "CCC")]
    assert ("CCC" in pool(turned)) is left_in


def test_a_control_must_be_in_the_falling_trend_that_day(turned):
    f = turned["bars"]["AAA"]
    turned["trend_by_symbol"]["CCC"].loc[f.index[20], "above_50"] = 1.0
    assert "CCC" not in pool(turned)


def test_a_missing_turn_list_is_an_error_not_an_empty_pool(turned):
    del turned["turns"]
    with pytest.raises(ValueError, match="turn"):
        pool(turned)


def test_the_turn_pool_uses_nothing_after_the_signal_date(cfg):
    from research.patterns import signals, trend
    from tests.research.patterns.conftest import bars_frame
    full = {f"S{i}": bars_frame(700, seed=i, drift=-0.001, vol=0.02) for i in range(12)}
    index, how = bars_frame(700, seed=99)["close"], for_pattern("double_bottom", cfg)

    def pools(end, at):
        bars = {s: f.loc[:end] for s, f in full.items()}
        trends = {s: trend.features(f, index.loc[:end], None, cfg["trend"])
                  for s, f in bars.items()}
        found = {s: signals.detect("double_bottom", s, f, cfg) for s, f in bars.items()}
        turns = {s: signals.turns("double_bottom", f, cfg) for s, f in bars.items()}
        table = variants.control_table(bars, trends, found, how, cfg, turns)
        return {s: variants.control_pool(s, at, table, trends, bars, cfg) for s in bars}
    dates = full["S0"].index
    seen = [pools(dates[i], dates[i]) for i in range(300, 690, 30)]
    assert seen == [pools(dates[-1], dates[i]) for i in range(300, 690, 30)]
    assert any(p for day in seen for p in day.values()), "some pools must not be empty"


def test_the_draws_can_pick_the_trade_itself_only_where_the_rules_say_so(control_inputs):
    """With few comparison stocks the sets vary less than the real result does. Letting a
    draw pick the trade itself, as a shuffle test does, puts that right."""
    led = control_inputs["ledger"].assign(r_net=1000.0, excess_ret=4000.0)
    control_inputs["ledger"], control_inputs["cfg"]["control"]["draws"] = led, 400
    plain, _ = variants.control_sets(**control_inputs)
    assert plain["mean_r_net"].max() < 100
    control_inputs["rules"] = replace(control_inputs["rules"], draw_the_trade=True)
    own, matched = variants.control_sets(**control_inputs)
    # Three trades, each picked one time in eight (itself and seven others).
    assert own["mean_r_net"].mean() == pytest.approx(1000 / 8, rel=0.25)
    assert own["mean_excess_ret"].mean() == pytest.approx(4000 / 8, rel=0.25)
    # It is no match for itself: seven others are not eight.
    control_inputs["cfg"]["control"]["min_matches"] = 8
    assert matched.all() and not variants.control_sets(**control_inputs)[1].any()


def test_likeness_compares_the_volatility_of_both_sides(market):
    """AAA has 2% a day; its four comparison stocks have their own."""
    f = market["bars"]["AAA"]
    ledger = pd.DataFrame([trade(f, 20, 25)])
    got = variants.likeness(ledger, **market)
    table = variants.control_table(**market)
    assert got["pattern_atr_pct"] == pytest.approx(2.0)
    assert got["pool_atr_pct"] == pytest.approx(
        table.loc[f.index[20], ["BBB", "CCC", "DDD", "EEE"]].mean())
    assert got["pool_size"] == 4
    market["cfg"]["control"]["nearest"] = 1                # CCC alone
    assert variants.likeness(ledger, **market)["pool_size"] == 1


def test_likeness_of_no_trades_is_no_reading(market):
    none = pd.DataFrame(columns=["symbol", "signal_date"])
    assert variants.likeness(none, **market) == {
        "pattern_atr_pct": None, "pool_atr_pct": None, "pool_size": None}


@pytest.mark.parametrize("name, label, taken", [
    ("bear_flag", "trend_down", 1), ("bear_flag", "range", 1), ("rally", "range", 1),
    ("bear_flag", "trend_up_quiet", 0), ("rally", "trend_up_volatile", 0),
    ("double_top", "trend_up_quiet", 1), ("double_top", "trend_down", 1)])
def test_a_bearish_half_trades_when_the_market_is_not_rising(cfg, name, label, taken):
    f = tape(30)
    rising = name == "double_top"                          # its trend is the rising one
    t = trend_frame(f, [1] * 30) if rising else falling(f, [1] * 30)
    regime = pd.Series(label, index=f.index, dtype=object)
    out = variants.entries_for("all_three", {"AAA": [signal(f, 10)]}, {"AAA": t}, regime,
                               {"AAA": f}, cfg, for_pattern(name, cfg))
    assert len(out) == taken


def test_each_trade_is_set_against_the_mean_of_its_own_pool(control_inputs):
    _, matched = variants.control_sets(**control_inputs)
    versus = variants.pool_means(**control_inputs)
    assert list(versus.index) == list(control_inputs["ledger"].index)
    assert list(versus.notna()) == list(matched) and matched.any()
    # By hand: every other stock bought on the first trade's date, by the same rules.
    given = {k: control_inputs[k] for k in ("bars", "trend_by_symbol", "regime", "index_frame",
                                            "cfg", "rules")}
    date = control_inputs["ledger"]["signal_date"].iloc[0]
    alone, _ = variants.simulate(
        [variants._plain_entry("x", s, date, given["bars"][s], given["trend_by_symbol"][s])
         for s in given["bars"] if s != "S0"], **given)
    assert len(alone) == 7 and versus.iloc[0] == pytest.approx(alone["r_net"].mean())
