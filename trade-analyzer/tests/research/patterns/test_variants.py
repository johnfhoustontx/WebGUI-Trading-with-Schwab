"""The four ablation variants and the matched control."""
import numpy as np
import pandas as pd
import pytest

from research.patterns import variants
from research.patterns.signals import Signal

UP, RANGE = "trend_up_quiet", "range"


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
                                regime, {"AAA": f}, cfg)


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


def trade(f, i, j):
    return pd.Series({"symbol": "AAA", "signal_date": f.index[i], "exit_date": f.index[j]})


def test_eligible_days_exclude_the_holding_window_and_the_cooldown_band(cfg):
    cfg["bull_flag"]["cooldown_bars"] = 3
    f = tape(60)
    days = variants.eligible_control_days(
        trade(f, 20, 30), trend_frame(f, [1] * 60), labels(f), [f.index[20], f.index[40]], f, cfg)
    got = [f.index.get_loc(d) for d in days]
    # Out: 17-23 and 37-43 (three bars either side of a signal), 20-30 (the real
    # trade's own window) and 59 (the last bar, which has no next open).
    assert got == [*range(0, 17), *range(31, 37), *range(44, 59)]


def test_eligible_days_need_the_trend_and_the_regime(cfg):
    f = tape(60)
    aligned = np.ones(60, bool)
    aligned[:50] = False
    r = labels(f)
    r.iloc[55:] = RANGE
    days = variants.eligible_control_days(trade(f, 20, 30), trend_frame(f, aligned), r,
                                          [f.index[20]], f, cfg)
    assert [f.index.get_loc(d) for d in days] == [50, 51, 52, 53, 54]


def test_eligible_days_widen_to_adjacent_years_then_drop(cfg):
    f = tape(900, start="2022-01-03")
    years = f.index.year
    real = trade(f, int(np.argmax(years == 2023)) + 50, int(np.argmax(years == 2023)) + 60)
    sig = [real["signal_date"]]
    both = variants.eligible_control_days(real, trend_frame(f, years != 2023), labels(f),
                                          sig, f, cfg)
    assert {d.year for d in both} == {2022, 2024}
    none = variants.eligible_control_days(real, trend_frame(f, years == 2025), labels(f),
                                          sig, f, cfg)
    assert none == []


@pytest.fixture
def control_inputs(make_bars, cfg):
    f = make_bars(400, seed=4, vol=0.02)
    ledger = pd.DataFrame([trade(f, 100, 110), trade(f, 200, 205), trade(f, 300, 312)])
    cfg["control"]["draws"] = 25
    return dict(ledger=ledger, bars={"AAA": f},
                trend_by_symbol={"AAA": trend_frame(f, [1] * 400)}, regime=labels(f),
                signals_by_symbol={"AAA": [signal(f, i) for i in (100, 200, 300)]},
                index_frame=f, cfg=cfg)


def test_control_sets_are_reproducible_and_sized(control_inputs):
    one = variants.control_sets(**control_inputs)
    pd.testing.assert_frame_equal(one, variants.control_sets(**control_inputs))
    assert list(one.columns) == ["draw", "n", "mean_r_net", "mean_excess_ret", "dropped"]
    assert len(one) == 25 and (one["n"] + one["dropped"] == 3).all()
    assert one["mean_r_net"].nunique() > 20, "the draws must differ from each other"
    control_inputs["cfg"]["control"]["seed"] = 1
    assert not one.equals(variants.control_sets(**control_inputs))


def test_control_trades_use_the_atr_stop_and_no_pattern_slippage(control_inputs, monkeypatch):
    seen = {}
    real = variants.simulate

    def spy(entries, *args, **kw):
        ledger, skipped = real(entries, *args, **kw)
        seen.update(ledger=ledger, kw=kw)
        return ledger, skipped
    monkeypatch.setattr(variants, "simulate", spy)
    control_inputs["cfg"]["stop"]["mode"] = "pattern"
    variants.control_sets(**control_inputs)
    led, f = seen["ledger"], control_inputs["bars"]["AAA"]
    assert (led["stop_mode"] == "atr").all() and seen["kw"]["one_per_symbol"] is False
    opens = f["open"].reindex(led["entry_date"]).to_numpy()
    assert led["entry_price"].to_numpy() == pytest.approx(opens * 1.0005)


def test_a_trade_with_no_eligible_day_is_dropped_and_counted(control_inputs):
    f = control_inputs["bars"]["AAA"]
    control_inputs["trend_by_symbol"] = {"AAA": trend_frame(f, [0] * 400)}
    out = variants.control_sets(**control_inputs)
    assert (out["n"] == 0).all() and (out["dropped"] == 3).all()
    assert out["mean_r_net"].isna().all()
