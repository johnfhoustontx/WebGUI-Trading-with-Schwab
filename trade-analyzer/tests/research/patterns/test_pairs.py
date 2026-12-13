"""A plug-in is found because its file is there, and its mistakes are said by name."""
import pandas as pd
import pytest

from research.patterns import config, draw, pairs, plugins, signals

PLUGIN = """
from research.patterns.pairs import Example, Pair, Rules, Shape

def find(chart, p):
    return [Shape(at=t, stop=1.0) for t in range(len(chart)) if chart.close[t] > p["over"]]

PAIR = Pair(bullish="{0}_up", bearish="{0}_down", family="continuation", find=find,
            rules=Rules({1}), found=(), not_found=())
"""
SETTINGS = "[{0}]\nover = 5\nhold_bars = 20\nquiet_bars = 5\n[about]\ntitle = 'x'\n"


@pytest.fixture
def drop_in(tmp_path, monkeypatch):
    """``drop_in(name, code, settings)`` adds the two files and looks again."""
    code_dir, settings_dir = tmp_path / "plugins", tmp_path / "patterns"
    code_dir.mkdir()
    settings_dir.mkdir()
    for f in config.PATTERN_SETTINGS_DIR.glob("*.toml"):
        (settings_dir / f.name).write_bytes(f.read_bytes())
    monkeypatch.setattr(plugins, "__path__", [*plugins.__path__, str(code_dir)])
    monkeypatch.setattr(config, "PATTERN_SETTINGS_DIR", settings_dir)
    added = []

    def add(name, code=None, settings=None):
        (code_dir / f"{name}.py").write_text(code or PLUGIN.format(name, ""))
        if settings != "none":
            (settings_dir / f"{name}.toml").write_text(settings or SETTINGS.format(name))
        added.append(name)
        pairs.halves.cache_clear()
        return pairs.halves()
    yield add
    monkeypatch.undo()
    import sys
    for name in added:
        sys.modules.pop(f"{plugins.__name__}.{name}", None)
        vars(plugins).pop(name, None)
    pairs.halves.cache_clear()


def test_two_files_are_all_a_new_pattern_takes(drop_in):
    assert "zz_new_up" in drop_in("zz_new")
    cfg = config.load()
    assert cfg["zz_new"] == {"over": 5, "hold_bars": 20, "quiet_bars": 5}
    f = draw.frame(pairs.Example("", ((0, 1), (9, 10))))
    assert [s.date for s in signals.detect("zz_new_up", "AAA", f, cfg)] == list(f.index[5:])
    # The seal still knows the earlier trials.
    assert config.config_hash(cfg, "pullback") == "1d9499b44b25d9ef"


@pytest.mark.parametrize("name, code, settings, said", [
    ("zz_a", "x = 1", None, "plugins/zz_a.py has no PAIR"),
    ("zz_b", None, "none", "needs config/patterns/zz_b.toml"),
    ("zz_c", None, "[other]\na = 1\n", "needs config/patterns/zz_c.toml"),
    ("zz_d", None, "not toml", "needs config/patterns/zz_d.toml"),
    ("zz_e", PLUGIN.format("zz_e", 'hold="nope"'), None, "zz_e.py names nope"),
    ("zz_h", PLUGIN.format("zz_h", "").replace("found=(),", "found=(), support=Support("
     "'x', 'nope', 'y'),", 1).replace("import Example", "import Support, Example"), None,
     "zz_h.py names nope"),
    ("zz_f", PLUGIN.format("zz_f", 'trend="up"'), None, "zz_f.py: 'up' is not one of"),
    ("zz_g", PLUGIN.format("zz_g", "").replace("zz_g_up", "pullback"), None,
     "zz_g.py: the name pullback is taken by plugins/pullback.py"),
])
def test_a_mistake_is_said_with_its_file(drop_in, name, code, settings, said):
    with pytest.raises(ValueError, match=said.replace(".", r"\.")):
        drop_in(name, code, settings)


def test_the_settings_words_never_reach_the_study():
    assert all("about" not in table for table in config.load().values())


def test_a_drawn_chart_runs_through_its_points():
    f = draw.frame(pairs.Example("", ((0, 100), (4, 120), (5, 90)), volume=((5, 7.0),)))
    assert list(f["close"]) == [100, 105, 110, 115, 120, 90]
    assert f["open"].iloc[5] == 120 and f["high"].iloc[5] == pytest.approx(120.6)
    assert f["low"].iloc[5] == pytest.approx(89.55) and f["volume"].iloc[5] == 7.0


def test_a_drawn_chart_may_give_a_day_of_its_own():
    f = draw.frame(pairs.Example("", ((0, 100), (4, 96), (6, 98)),
                                 candles=((4, 97.2, 97.5, 93.0, 97.4),)))
    assert list(f.iloc[4][["open", "high", "low", "close"]]) == [97.2, 97.5, 93.0, 97.4]
    assert f["open"].iloc[5] == 97.4 and f["close"].iloc[5] == 97.0   # the next day opens there
    assert f["close"].iloc[3] == 97.0


# ── the bearish half: the same code on the chart turned upside down ──────────────────
def test_turning_a_chart_over(make_bars):
    f = make_bars(300, vol=0.03)
    g = pairs.turn_over(f)
    assert (g["high"] >= g[["open", "close", "low"]].max(axis=1)).all()
    assert (g["low"] <= g[["open", "close"]].min(axis=1)).all()
    assert g["close"].iloc[0] == pytest.approx(f["close"].iloc[0])
    assert (g["close"] * f["close"]).to_numpy() == pytest.approx(f["close"].iloc[0] ** 2)
    assert (g["volume"] == f["volume"]).all()
    pd.testing.assert_frame_equal(pairs.turn_over(g), f, rtol=1e-12, check_freq=False)
    pd.testing.assert_frame_equal(pairs.turn_over(f[:100]), g[:100], check_exact=True)


@pytest.mark.parametrize("name", ["bear_flag", "double_top", "rally"])
def test_a_bearish_signal_is_given_in_real_prices(name, make_bars, cfg):
    cfg["bull_flag"].update(pole_min_pct=5.0, max_retrace=0.9)
    f = make_bars(1200, seed=4, vol=0.025)
    half = pairs.halves()[name]
    over = pairs.turn_over(f)
    found = signals.detect(name, "AAA", f, cfg)
    twins = signals.detect(half.pair.bullish, "AAA", over, cfg)
    assert len(found) == len(twins) > 3
    k = f["close"].iloc[0] ** 2
    for s, twin in zip(found, twins):
        close = f.at[s.date, "close"]
        assert (s.date, s.side, s.pattern) == (twin.date, "short", name)
        assert s.entry_ref == close and s.invalidation > close
        assert s.invalidation == pytest.approx(k / twin.invalidation)
        if twin.measured_move is not None:
            target = k / (over.at[s.date, "close"] + twin.measured_move)
            assert 0 < target < close and s.measured_move == pytest.approx(close - target)


def test_ordinary_events_of_the_bearish_half_are_highs(make_bars, cfg):
    f = make_bars(900, seed=4, vol=0.02)
    tops = signals.turns("double_top", f, cfg)
    assert tops == signals.turns("double_bottom", pairs.turn_over(f), cfg)
    assert len(tops) > 5 and tops != signals.turns("double_bottom", f, cfg)


def test_every_pair_has_two_halves_on_one_table():
    for half in pairs.halves().values():
        other = {half.pair.bullish, half.pair.bearish} - {half.name}
        twin = pairs.halves()[other.pop()]
        assert (twin.table, twin.side) == (half.table, -half.side)


def test_a_plug_in_may_not_take_the_name_of_a_shared_table():
    pair = pairs.halves()["bull_flag"].pair
    with pytest.raises(ValueError, match=r"plugins/trend\.py.*shared"):
        pairs._check("trend", pair)


def test_a_settings_file_without_a_table_is_named(monkeypatch, tmp_path):
    (tmp_path / "zz.toml").write_text("zz = 5")
    monkeypatch.setattr(config, "PATTERN_SETTINGS_DIR", tmp_path)
    with pytest.raises(ValueError, match=r"plugins/zz\.py needs config/patterns/zz\.toml"):
        pairs._check("zz", pairs.halves()["bull_flag"].pair)
