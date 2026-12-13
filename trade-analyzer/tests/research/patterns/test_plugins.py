"""What every pattern plug-in must do, both halves. A new plug-in is tested by being here.

A bearish half gets each drawn chart upside down, so both halves are held to the same
examples. ``test_no_edge`` adds the last check: no luck where there is no edge.
"""
import copy

import numpy as np
import pandas as pd
import pytest

from research.patterns import config, draw, pairs, run, seal, signals
from research.patterns.causal import assert_causal, truncate_frame
from tests.research.patterns.conftest import bars_frame
from tests.research.patterns.test_bars import FakeSource
from tests.research.patterns.test_run import TODAY

HALVES = pairs.halves()
TABLES = sorted({h.table for h in HALVES.values()})
every_half = pytest.mark.parametrize("name", HALVES)


def seen(half, chart):
    return chart if half.side > 0 else pairs.turn_over(chart)


def examples(which):
    return [pytest.param(name, e, id=f"{name}: {e.words}")
            for name, half in HALVES.items() for e in getattr(half.pair, which)]


SHIPPED = config.load()


def loosened(name):
    cfg = copy.deepcopy(SHIPPED)
    cfg["data"]["years"] = 2                  # all the made-up bars reach
    half = HALVES[name]
    cfg[half.table].update(half.pair.loosened)
    return cfg


def made_up(name, at_least=3):
    """A made-up stock on which the pattern shows a few times."""
    for seed in range(60):
        f = bars_frame(900, seed=seed, vol=0.02, drift=0.0)
        if len(signals.detect(name, "AAA", f, loosened(name))) >= at_least:
            return f
    raise AssertionError(f"{name} never shows {at_least} times in 60 made-up stocks: give the "
                         "plug-in looser settings in ``loosened``")


# ── its own examples ────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("name, example", examples("found"))
def test_a_drawn_example_is_found_on_its_day_and_on_no_other(name, example, cfg):
    f = seen(HALVES[name], draw.frame(example))
    got = signals.detect(name, "AAA", f, cfg)
    assert [f.index.get_loc(s.date) for s in got] == [example.at]
    (s,) = got
    below = s.invalidation < s.entry_ref
    assert below if HALVES[name].side > 0 else s.invalidation > s.entry_ref
    assert s.measured_move is None or s.measured_move > 0


@pytest.mark.parametrize("name, example", examples("not_found"))
def test_a_drawn_near_miss_is_not_found(name, example, cfg):
    assert signals.detect(name, "AAA", seen(HALVES[name], draw.frame(example)), cfg) == []


@every_half
def test_it_draws_at_least_one_example_and_two_near_misses(name):
    pair = HALVES[name].pair
    assert len(pair.found) >= 1 and len(pair.not_found) >= 2


# ── honesty ─────────────────────────────────────────────────────────────────────────
@every_half
def test_it_sees_nothing_after_its_own_date(name):
    cfg, f = loosened(name), made_up(name)
    assert_causal(lambda d: signals.signals_frame(signals.detect(name, "AAA", d, cfg)),
                  f, truncate_frame, f.index[100:], cuts=15)
    # A cut on the very day of a signal, and the day before it: the likeliest to show it.
    for s in signals.detect(name, "AAA", f, cfg):
        at = f.index.get_loc(s.date)
        assert signals.detect(name, "AAA", f[:at + 1], cfg)[-1].date == s.date
        assert s.date not in [x.date for x in signals.detect(name, "AAA", f[:at], cfg)]
        # Later days made wild instead of missing show even a small glance ahead.
        wild = f.copy()
        wild.iloc[at + 1:] *= 100.0
        twin = [x for x in signals.detect(name, "AAA", wild, cfg) if x.date == s.date]
        assert repr(twin) == repr([s])                  # repr: a missing figure is NaN
    if signals.turns(name, f, cfg) is not None:
        assert_causal(lambda d: pd.DataFrame(
            {"date": pd.to_datetime(signals.turns(name, d, cfg))}),
                      f, truncate_frame, f.index[100:], cuts=15)
        assert len(signals.turns(name, f, cfg)) > len(signals.detect(name, "AAA", f, cfg))


@every_half
def test_a_signal_s_levels_are_on_the_right_sides(name):
    f, side = made_up(name), HALVES[name].side
    for s in signals.detect(name, "AAA", f, loosened(name)):
        assert s.entry_ref == f.at[s.date, "close"]
        assert side * (s.entry_ref - s.invalidation) > 0
        if s.date >= f.index[30]:                       # the ATR exists by then
            assert all(np.isfinite(v) for v in s.features.values())


@every_half
def test_a_flat_or_very_short_stock_gives_nothing_and_no_error(name, cfg):
    flat = bars_frame(300)
    flat[["open", "high", "low", "close"]] = 100.0
    for f in (flat, bars_frame(300)[:0], bars_frame(1)):
        assert signals.detect(name, "AAA", f, cfg) == []
        assert not signals.turns(name, f, cfg)
    for n in range(2, 25):
        signals.detect(name, "AAA", bars_frame(n, vol=0.03), cfg)
        signals.turns(name, bars_frame(n, vol=0.03), cfg)


@pytest.mark.parametrize("table", TABLES)
def test_its_settings_move_only_its_own_two_hashes(table, cfg):
    was = {n: config.config_hash(cfg, n) for n in HALVES}
    for key, value in cfg[table].items():
        changed = copy.deepcopy(cfg)
        changed[table][key] = value + 1
        moved = {n for n in HALVES if config.config_hash(changed, n) != was[n]}
        assert moved == {n for n, h in HALVES.items() if h.table == table}, key


# ── a whole run ─────────────────────────────────────────────────────────────────────
TWELVE = {f"S{i:02d}": "XLK" for i in range(12)}


@pytest.fixture(scope="module")
def snapshot(tmp_path_factory):
    frames = {s: bars_frame(1250, seed=i, drift=0.0, vol=0.02) for i, s in enumerate(TWELVE)}
    frames |= {"SPY": bars_frame(1250, seed=50, drift=0.0, vol=0.006),
               "XLK": bars_frame(1250, seed=51, drift=0.0, vol=0.008)}
    out = tmp_path_factory.mktemp("plugins")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(config, "load", lambda: loosened(next(iter(HALVES))))
        assert run.main(["fetch"], source=FakeSource(frames), out_dir=out, universe=TWELVE,
                        today=TODAY) == 0
    return next(out.glob("bars-*.pkl"))


@every_half
def test_it_runs_from_the_command_line(name, snapshot, tmp_path, monkeypatch):
    cfg = loosened(name)
    cfg["control"].update(draws=10, min_matches=1)
    cfg["chance"]["shuffles"] = 1
    monkeypatch.setattr(config, "load", lambda: cfg)
    assert run.main(["ablation", "--pattern", name, "--snapshot", str(snapshot)],
                    out_dir=tmp_path, universe=TWELVE) == 0
    folder = tmp_path / f"trial-001-{name}-recent"
    side = HALVES[name].side
    for variant in ("pattern_only", "trend_only"):
        led = pd.read_csv(folder / f"ledger-{variant}.csv")
        assert len(led) > 0, variant
        assert (side * (led["entry_price"] - led["stop"]) > 0).all()
        lost = led[led["exit_reason"] == "stop"]
        assert len(lost) and (lost["r_net"] < 0).all()
        assert (side * (led["exit_price"] - led["entry_price"]) * led["r_net"] >= 0).all()
    title = name.replace("_", " ")
    assert f"# {title.capitalize()} ablation" in (folder / "report.md").read_text("utf-8")


@pytest.mark.parametrize("name", [n for n, h in HALVES.items() if h.pair.support])
def test_support_moves_no_trade_and_no_verdict(name, snapshot, tmp_path, monkeypatch):
    texts, files = [], []
    for at in (0.8, 1.2):
        cfg = loosened(name)
        cfg["control"].update(draws=10, min_matches=1)
        cfg["chance"].update(shuffles=1, support_splits=20)
        cfg[HALVES[name].table][HALVES[name].pair.support.at] = at
        monkeypatch.setattr(config, "load", lambda cfg=cfg: cfg)
        out = tmp_path / str(at)
        out.mkdir()
        assert run.main(["ablation", "--pattern", name, "--snapshot", str(snapshot)],
                        out_dir=out, universe=TWELVE) == 0
        folder = out / f"trial-001-{name}-recent"
        files.append({f.name: f.read_bytes() for f in folder.glob("*.csv")})
        texts.append((folder / "report.md").read_text("utf-8"))
        (record,) = seal.trials(out / "trials.jsonl")
        assert isinstance(record["support"], bool)
    assert files[0] == files[1] and len(files[0]) == 5
    head = [t.split("## What supports a signal")[0] for t in texts]
    assert head[0] == head[1] and len(head[0]) < len(texts[0])
    assert "| 0.80 or more |" in texts[0] and "| 1.20 or more |" in texts[1]
