# Pattern, Regime and Trend Pipeline (Slice 1) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An offline research tool that runs four ablation variants and a matched control for the bull flag on one frozen snapshot of daily bars, and reports whether the pattern adds edge over trend plus regime.

**Architecture:** A new package `trade-analyzer/research/patterns/`, run by hand from `run.py`. A bar source writes one snapshot file; every layer (regime, trend, pattern) is a pure, causal function of that snapshot; one simulator turns entries into a trade ledger; a report compares variants and appends to a trial log. Nothing is imported by a service or by `webgui/`.

**Tech Stack:** Python 3.11, numpy, pandas, pytest. No new dependency.

**Spec:** [docs/plans/2026-12-12-pattern-regime-trend-pipeline-design.md](2026-12-12-pattern-regime-trend-pipeline-design.md). Read it first; this plan argues from it.

## Global Constraints

- numpy and pandas only. Nothing is added to `requirements.txt` or `requirements.lock`.
- No import from `services/` or `webgui/`. No service, page or scheduler imports this package.
- Long only. No orders of any kind; nothing writes to a paper book.
- Every threshold is read from `config/pattern_lab.toml` through `shared/config_toml.toml_loader`. No literal thresholds in code.
- Every feature, label and signal at bar `t` uses bars up to and including `t`. An entry fills no earlier than the next bar's open.
- Same snapshot and config give the same ledger, byte for byte. Every random draw comes from `numpy.random.default_rng(seed)` with the seed from config.
- No test reaches the proxy or the network. The Schwab fetch is injected and faked in tests.
- Write test files with the editor, never with a shell heredoc.
- Tests run from inside `trade-analyzer`. `$PY` below is the shared venv's Python: `"D:\WebGUI Trading with Schwab\.venv\Scripts\python.exe"`.
- Generated files go in `trade-analyzer/data/research/patterns/` (already gitignored by `trade-analyzer/data/`).
- A bar frame is always: a `DatetimeIndex` named `date`, sorted, unique, with float columns `open`, `high`, `low`, `close`, `volume`.
- The four regime labels are exactly `trend_up_quiet`, `trend_up_volatile`, `range`, `trend_down`.
- One commit per task. Do not push; do not promote.

## Review Focus

Inputs the design implies but does not spell out. Each has a test in the task named.

1. **A stop at or above the entry price** (a flag low not below the next open, or an ATR of zero): the trade is skipped with reason `open_below_stop`, never sized with zero or negative risk. Task 7.
2. **A signal on the snapshot's last bar** (no next bar to fill on): skipped with reason `no_next_bar`. Task 7.
3. **Schwab candles that arrive unsorted, with a duplicate date, or with a missing field:** the snapshot sorts, keeps the last of a duplicate, and drops a symbol whose candles lack a column, recording why. Task 2.
4. **A symbol shorter than the warm-up, or a NaN regime or ATR on the entry day:** no feature is invented; the entry is skipped with `no_regime` or `no_atr`. Tasks 4, 5, 7.
5. **A flat or halted stretch** (high equals low, zero volume): no division by zero in the flag's retracement, tightness or volume ratios; such a window yields no signal. Task 6.

---

### Task 0: The data check (no code; needs the operator)

The design makes this the first step. It decides whether the build proceeds.

- [ ] **Step 1: Ask the proxy on the box for NVDA's daily bars**

Run on the prod box (the operator runs it, or allows it):

```bash
curl -s "http://127.0.0.1:8100/pricehistory?symbol=NVDA&periodType=year&period=20&frequencyType=daily&frequency=1" > /tmp/nvda.json
```

- [ ] **Step 2: Read three things from the answer**

The first candle's date (how many years came back), and the closes on 2024-06-07 and 2024-06-10. NVDA split 10 for 1 between them. A ratio near 1 means split-adjusted; near 10 means not.

- [ ] **Step 3: Act on the design's table**

| Finding | Then |
|---|---|
| Split-adjusted, five or more years | Continue with Task 1 |
| Split-adjusted, fewer than five years | Continue; note the count for the report |
| Not split-adjusted | **Stop. Ask the operator.** Do not build a split adjuster without a decision |

Record the finding in the commit message of Task 2 and in `SchwabBars.ADJUSTED` (Task 2).

---

### Task 1: Config and package scaffold

**Files:**
- Create: `config/pattern_lab.toml`
- Create: `trade-analyzer/research/patterns/__init__.py` (empty)
- Create: `trade-analyzer/research/patterns/config.py`
- Modify: `repo_paths.py` (add one constant beside `SWING_MODEL_TOML`)
- Modify: `webgui/config_schema.py` (add a `ConfigFile` and register it where `_SWING_MODEL` is registered)
- Modify: `CLAUDE.md` (add `pattern_lab` to the "The files:" list under "Paths, ports and configuration"; nothing else)
- Test: `trade-analyzer/tests/research/patterns/__init__.py` (empty), `trade-analyzer/tests/research/patterns/test_config.py`

**Interfaces:**
- Produces: `repo_paths.PATTERN_LAB_TOML`; `repo_paths.PATTERN_LAB_DATA = TRADE_ANALYZER / "data" / "research" / "patterns"`; `research.patterns.config.load() -> dict` and `config.reset()`; `config.DEFAULTS` (a dict equal to the file below); `config.config_hash(cfg: dict) -> str` (sha256 of the sorted JSON, first 16 hex).

The shipped file, in full. These values are fixed before the first run; the ones the design did not state are chosen here and are part of the pre-registered run.

```toml
# Pattern, regime and trend research pipeline (trade-analyzer/research/patterns).
# Read at run time by run.py: nothing to restart. Research only: no service reads it.

[data]
years = 5
min_bars = 300
split_suspect_pct = 45.0
index_symbol = "SPY"

[regime]
fast_ma = 50
slow_ma = 200
slope_lookback = 20
vol_window = 20
vol_ref_window = 252
vol_hi_q = 0.80
breadth_ma = 50
breadth_min = 50.0
confirm_days = 2
allowed_long = ["trend_up_quiet", "trend_up_volatile"]

[trend]
fast_ma = 50
slow_ma = 200
atr_period = 14
rs_min = 0.0

[bull_flag]
pole_min_pct = 10.0
pole_max_bars = 15
max_retrace = 0.5
flag_min_bars = 3
flag_max_bars = 15
volume_ma = 20
tight_bars = 3
cooldown_bars = 10

[entry]
max_gap_atr = 1.0

[stop]
mode = "atr"
atr_mult = 2.0

[target]
mode = "r_multiple"
r_mult = 2.0

[time_limit_bars]
trend_up_quiet = 20
trend_up_volatile = 20
range = 10
trend_down = 10

[flip]
action = "hold"
tighten_atr = 1.5

[size]
equity = 100000.0
risk_pct = 0.5

[costs]
commission_per_share = 0.0
slippage_bps = 5.0
breakout_entry_slippage_bps = 15.0

[control]
draws = 200
seed = 20261212

[verdict]
min_trades = 100
control_percentile = 95.0
```

- [ ] **Step 1: Write the failing tests** in `test_config.py`

```python
import tomllib
from repo_paths import PATTERN_LAB_TOML
from research.patterns import config

def test_defaults_equal_the_shipped_file():
    with open(PATTERN_LAB_TOML, "rb") as fh:
        assert config.DEFAULTS == tomllib.load(fh)

def test_load_returns_the_primary_run():
    cfg = config.load()
    assert cfg["stop"] == {"mode": "atr", "atr_mult": 2.0}
    assert cfg["target"] == {"mode": "r_multiple", "r_mult": 2.0}
    assert cfg["flip"]["action"] == "hold"
    assert cfg["regime"]["allowed_long"] == ["trend_up_quiet", "trend_up_volatile"]
    assert cfg["data"]["years"] == 5

def test_config_hash_is_stable_and_order_free():
    a = {"x": 1, "y": {"b": 2, "a": 3}}
    b = {"y": {"a": 3, "b": 2}, "x": 1}
    assert config.config_hash(a) == config.config_hash(b)
    assert config.config_hash(a) != config.config_hash({"x": 2, "y": {"b": 2, "a": 3}})
```

- [ ] **Step 2: Run to verify they fail**

Run: `cd trade-analyzer && $PY -m pytest tests/research/patterns/test_config.py -q`
Expected: FAIL (module `research.patterns` not found).

- [ ] **Step 3: Implement.** `config.py` builds `load, reset = toml_loader(PATTERN_LAB_TOML, DEFAULTS, label="pattern_lab.toml")`, as `fit_swing_model.py` does for its file. In `webgui/config_schema.py`, model the new `ConfigFile` on `_SWING_MODEL`: one `Section` per TOML table, one `Field` per key, `restart=()`. Use the field kinds existing entries use for a choice (`stop.mode`: `pattern`, `atr`; `target.mode`: `r_multiple`, `measured_move`; `flip.action`: `hold`, `tighten_stop`, `exit`) and for a list of words (`regime.allowed_long`). Help text in plain words, spelled out, no acronyms a trader would not use.

- [ ] **Step 4: Run the tests**

Run: `cd trade-analyzer && $PY -m pytest tests/research/patterns/test_config.py -q` — Expected: PASS.
Run: `cd webgui && $PY -m pytest tests/test_config_schema.py -q` — Expected: PASS, including the three per-file tests for `pattern_lab.toml`.
Run: `$PY -m pytest tests/test_claude_md_size.py -q` from the repo root — Expected: PASS.

- [ ] **Step 5: Commit** — `feat(research): config and scaffold for the pattern pipeline`

---

### Task 2: Bar source and snapshot

**Files:**
- Create: `trade-analyzer/research/patterns/bars.py`
- Test: `trade-analyzer/tests/research/patterns/test_bars.py`, `trade-analyzer/tests/research/patterns/conftest.py`

**Interfaces:**
- Consumes: `config.load()`, `repo_paths.PROXY_URL`, `repo_paths.PATTERN_LAB_DATA`.
- Produces:
  - `COLUMNS = ("open", "high", "low", "close", "volume")`
  - `@dataclass(frozen=True) class BarSet: bars: dict[str, pd.DataFrame]; meta: dict`
  - `class BarSource(Protocol): NAME: str; SURVIVORSHIP_FREE: bool; ADJUSTED: str; def fetch(self, symbol: str, years: int) -> list[dict] | None`
  - `class SchwabBars(BarSource)` with `NAME = "schwab"`, `SURVIVORSHIP_FREE = False`, `ADJUSTED` set from Task 0's finding (`"split"`, `"split_and_dividend"`, `"none"` or `"unknown"`), and `__init__(self, get=None)` where `get` defaults to `requests.get` (so tests inject a fake).
  - `to_frame(candles: list[dict]) -> pd.DataFrame | None`
  - `suspect_splits(frame: pd.DataFrame, pct: float) -> list[pd.Timestamp]`
  - `build_snapshot(source: BarSource, symbols: list[str], cfg: dict, today: datetime.date) -> BarSet`
  - `snapshot_key(symbols: list[str], years: int, source: str) -> str`
  - `save_snapshot(barset: BarSet, directory: Path) -> Path`, `load_snapshot(path: Path) -> BarSet`, `latest_snapshot(directory: Path) -> Path | None`
  - `conftest.py` fixtures used by every later task: `make_bars(n=600, seed=0, drift=0.0005, vol=0.01, start="2021-01-04") -> pd.DataFrame` (a seeded random walk in the bar-frame format, business days) and `cfg` (a deep copy of `config.DEFAULTS`).

`meta` keys: `source`, `survivorship_free`, `adjusted`, `fetched` (ISO date), `years`, `symbols_requested`, `symbols_returned`, `dropped` (`{symbol: reason}` with reasons `no_data`, `bad_columns`, `too_short`, `suspect_split`), `first` and `last` (`{symbol: ISO date}`), `key`.

- [ ] **Step 1: Write the failing tests**

```python
def test_to_frame_sorts_and_keeps_the_last_duplicate():
    c = [{"datetime": 1704326400000, "open": 2, "high": 3, "low": 1, "close": 2, "volume": 10},
         {"datetime": 1704240000000, "open": 1, "high": 2, "low": 1, "close": 1, "volume": 5},
         {"datetime": 1704326400000, "open": 2, "high": 3, "low": 1, "close": 9, "volume": 10}]
    f = bars.to_frame(c)
    assert list(f.columns) == list(bars.COLUMNS) and f.index.name == "date"
    assert f.index.is_monotonic_increasing and f.index.is_unique
    assert f["close"].iloc[-1] == 9.0

def test_to_frame_refuses_candles_missing_a_column():
    assert bars.to_frame([{"datetime": 1704240000000, "close": 1}]) is None

def test_suspect_splits_flags_a_one_day_halving(make_bars):
    f = make_bars(400); f.iloc[200:] *= 0.5
    assert bars.suspect_splits(f, 45.0) == [f.index[200]]

def test_build_snapshot_drops_and_explains(make_bars, cfg):
    good, split = make_bars(400, seed=1), make_bars(400, seed=2); split.iloc[200:] *= 0.1
    src = FakeSource({"AAA": good, "BBB": make_bars(100), "CCC": split, "DDD": None})
    bs = bars.build_snapshot(src, ["AAA", "BBB", "CCC", "DDD"], cfg, datetime.date(2026, 12, 12))
    assert list(bs.bars) == ["AAA"]
    assert bs.meta["dropped"] == {"BBB": "too_short", "CCC": "suspect_split", "DDD": "no_data"}
    assert bs.meta["symbols_requested"] == 4 and bs.meta["symbols_returned"] == 1
    assert bs.meta["survivorship_free"] is False and bs.meta["source"] == "fake"

def test_snapshot_round_trips_and_key_ignores_order(tmp_path, make_bars, cfg):
    bs = bars.build_snapshot(FakeSource({"AAA": make_bars(400)}), ["AAA"], cfg, datetime.date(2026, 12, 12))
    back = bars.load_snapshot(bars.save_snapshot(bs, tmp_path))
    pd.testing.assert_frame_equal(back.bars["AAA"], bs.bars["AAA"])
    assert back.meta == bs.meta
    assert bars.snapshot_key(["A", "B"], 5, "x") == bars.snapshot_key(["B", "A"], 5, "x")
    assert bars.snapshot_key(["A", "B"], 5, "x") != bars.snapshot_key(["A", "B"], 6, "x")

def test_schwab_source_makes_the_documented_request():
    seen = {}
    def get(url, params, timeout):
        seen.update(url=url, params=params)
        return FakeResponse({"candles": [...]})   # three valid candles
    out = bars.SchwabBars(get=get).fetch("SPY", 5)
    assert seen["url"].endswith("/pricehistory")
    assert seen["params"] == {"symbol": "SPY", "periodType": "year", "period": 5,
                              "frequencyType": "daily", "frequency": 1}
    assert len(out) == 3
```

`FakeSource` (in the test file) implements `BarSource` over a dict of frames, returning candle dicts; `NAME = "fake"`.

- [ ] **Step 2: Run to verify they fail** — `cd trade-analyzer && $PY -m pytest tests/research/patterns/test_bars.py -q` — Expected: FAIL.

- [ ] **Step 3: Implement `bars.py`.** The Schwab answer may be wrapped as `{"data": {...}}`; unwrap it as `fit_swing_model.fetch_daily` does. `build_snapshot` fetches with a thread pool of 8 (as `fit_swing_model.fetch_all`). The snapshot is one pickle named `bars-<key>.pkl`, as `panel_cache.py` does. `latest_snapshot` picks the newest by `meta["fetched"]`, then by file name.

- [ ] **Step 4: Run the tests** — Expected: PASS.

- [ ] **Step 5: Commit** — `feat(research): swappable bar source and frozen snapshot`

---

### Task 3: Lookahead harness and indicators

**Files:**
- Create: `trade-analyzer/research/patterns/causal.py`, `trade-analyzer/research/patterns/indicators.py`
- Test: `trade-analyzer/tests/research/patterns/test_causal.py`, `test_indicators.py`

**Interfaces:**
- Produces:
  - `causal.truncate_frame(frame, cut) -> pd.DataFrame` (rows at or before `cut`); `causal.truncate_bars(bars: dict, cut) -> dict`
  - `causal.assert_causal(fn, data, truncate, dates, cuts=5, seed=0) -> None`: `fn(data)` returns a Series or DataFrame indexed by date (or with a `date` column). For each of `cuts` dates drawn from `dates` with `default_rng(seed)`, the rows dated at or before the cut must be equal between `fn(data)` and `fn(truncate(data, cut))`, NaN equal to NaN. Raises `AssertionError` naming the cut date.
  - `indicators.sma(s, n)`, `indicators.atr(frame, n)` (Wilder smoothing of true range), `indicators.realized_vol(close, n)` (rolling std of daily returns), `indicators.trailing_quantile(s, window, q)`. Each returns a Series on the input's index, NaN until `n` (or `window`) bars exist.

- [ ] **Step 1: Write the failing tests**

```python
def test_assert_causal_passes_a_trailing_mean(make_bars):
    f = make_bars(300)
    causal.assert_causal(lambda d: d["close"].rolling(20).mean(), f,
                         causal.truncate_frame, f.index[50:], cuts=8)

def test_assert_causal_catches_a_full_sample_statistic(make_bars):
    f = make_bars(300)
    with pytest.raises(AssertionError):
        causal.assert_causal(lambda d: d["close"] - d["close"].mean(), f,
                             causal.truncate_frame, f.index[50:], cuts=8)

def test_assert_causal_catches_a_centred_window(make_bars):
    f = make_bars(300)
    with pytest.raises(AssertionError):
        causal.assert_causal(lambda d: d["close"].rolling(5, center=True).mean(), f,
                             causal.truncate_frame, f.index[50:], cuts=8)

def test_atr_matches_a_hand_calculation():
    f = frame(high=[10, 11, 12, 11], low=[9, 10, 10, 9], close=[9.5, 10.5, 11, 10])
    # true ranges: 1, 1.5, 2, 2 ; Wilder n=2: seed mean(1, 1.5)=1.25 ; then (1.25+2)/2=1.625 ; (1.625+2)/2=1.8125
    out = indicators.atr(f, 2)
    assert np.isnan(out.iloc[0]) and out.iloc[1:].round(4).tolist() == [1.25, 1.625, 1.8125]

@pytest.mark.parametrize("fn", [
    lambda d: indicators.sma(d["close"], 50), lambda d: indicators.atr(d, 14),
    lambda d: indicators.realized_vol(d["close"], 20),
    lambda d: indicators.trailing_quantile(indicators.realized_vol(d["close"], 20), 100, 0.8)])
def test_every_indicator_is_causal(make_bars, fn):
    f = make_bars(400)
    causal.assert_causal(fn, f, causal.truncate_frame, f.index[150:], cuts=6)
```

- [ ] **Step 2: Run to verify they fail.** Expected: FAIL.
- [ ] **Step 3: Implement both modules.** `indicators.py` carries a one-line note that the repo's other ATR functions live in hyphenated app folders and cannot be imported here.
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5: Commit** — `feat(research): lookahead harness and causal indicators`

---

### Task 4: Regime layer

**Files:**
- Create: `trade-analyzer/research/patterns/regime.py`
- Test: `trade-analyzer/tests/research/patterns/test_regime.py`

**Interfaces:**
- Consumes: `indicators.*`, `cfg["regime"]`.
- Produces:
  - `LABELS = ("trend_up_quiet", "trend_up_volatile", "range", "trend_down")`
  - `breadth(bars: dict[str, pd.DataFrame], ma: int) -> pd.Series`: per date, the percent (0 to 100) of stocks whose close is above their own `ma`-day average, counting only stocks whose average exists that day; NaN when none do.
  - `raw_labels(index_frame, breadth_series, rcfg) -> pd.Series` (object dtype, NaN in warm-up)
  - `confirm(raw: pd.Series, days: int) -> pd.Series`: the label changes to a new raw label on the close where that label has appeared on `days` consecutive closes; NaN until the first confirmation.
  - `classify(index_frame, bars, rcfg) -> pd.Series`: `confirm(raw_labels(...), rcfg["confirm_days"])`.

Rules for `raw_labels`, first match wins (design, "Regime layer"): `trend_down` when close < slow average and the fast average is below its value `slope_lookback` bars ago; `trend_up_volatile` when close > slow average, fast average above its value `slope_lookback` bars ago, breadth >= `breadth_min`, and realised volatility above its trailing `vol_hi_q` quantile over `vol_ref_window`; `trend_up_quiet` the same with volatility at or below it; otherwise `range`. NaN whenever any input is NaN.

- [ ] **Step 1: Write the failing tests**

```python
def test_breadth_counts_only_stocks_with_an_average(make_bars):
    up = make_bars(120, seed=1, drift=0.01, vol=0.001)
    late = make_bars(120, seed=2, drift=-0.01, vol=0.001).iloc[80:]
    b = regime.breadth({"UP": up, "LATE": late}, 50)
    assert b.iloc[60] == 100.0            # LATE has no 50-day average yet
    assert b.iloc[-1] == 50.0             # UP above, LATE below

def test_confirm_needs_consecutive_closes():
    raw = pd.Series(["a", "a", "b", "a", "b", "b", "b"])
    assert regime.confirm(raw, 2).tolist() == [np.nan, "a", "a", "a", "a", "b", "b"]

def test_steady_rise_is_trend_up_and_steady_fall_is_trend_down(make_bars, cfg):
    up = make_bars(700, seed=3, drift=0.002, vol=0.004)
    down = make_bars(700, seed=4, drift=-0.002, vol=0.004)
    assert regime.classify(up, {"A": up}, cfg["regime"]).iloc[-1] in ("trend_up_quiet", "trend_up_volatile")
    assert regime.classify(down, {"A": down}, cfg["regime"]).iloc[-1] == "trend_down"

def test_weak_breadth_turns_an_uptrend_into_range(make_bars, cfg):
    idx = make_bars(700, seed=3, drift=0.002, vol=0.004)
    weak = {s: make_bars(700, seed=10 + i, drift=-0.002, vol=0.004) for i, s in enumerate("ABCD")}
    assert regime.classify(idx, weak, cfg["regime"]).iloc[-1] == "range"

def test_labels_are_nan_through_the_warm_up(make_bars, cfg):
    f = make_bars(700)
    out = regime.classify(f, {"A": f}, cfg["regime"])
    assert out.iloc[:250].isna().all() and set(out.dropna()) <= set(regime.LABELS)

def test_regime_is_causal(make_bars, cfg):
    data = {"index": make_bars(700, seed=5), "bars": {s: make_bars(700, seed=20 + i) for i, s in enumerate("ABC")}}
    fn = lambda d: regime.classify(d["index"], d["bars"], cfg["regime"])
    trunc = lambda d, cut: {"index": causal.truncate_frame(d["index"], cut), "bars": causal.truncate_bars(d["bars"], cut)}
    causal.assert_causal(fn, data, trunc, data["index"].index[300:], cuts=8)
```

- [ ] **Step 2: Run to verify they fail.** Expected: FAIL.
- [ ] **Step 3: Implement `regime.py`.**
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5: Commit** — `feat(research): four-state market regime`

---

### Task 5: Trend layer

**Files:**
- Create: `trade-analyzer/research/patterns/trend.py`
- Test: `trade-analyzer/tests/research/patterns/test_trend.py`

**Interfaces:**
- Consumes: `indicators.*`; `src.analysis.factors.rs_spy` and `rs_sector` (they take a frame with `datetime` and `close` columns plus `ref_close`, a Series indexed by datetime); `cfg["trend"]`.
- Produces:
  - `as_factor_frame(frame) -> pd.DataFrame` (the bar frame with its index turned into a `datetime` column)
  - `features(frame, index_close: pd.Series, sector_close: pd.Series | None, tcfg) -> pd.DataFrame` on the frame's index, columns exactly: `above_50`, `above_200`, `stack_up`, `rs_spy`, `rs_sector`, `dist_atr`, `atr`, `aligned_long`.

`aligned_long` is `above_50 and stack_up and rs_spy > rs_min`, and False wherever any of the three inputs is NaN. `rs_sector` is all NaN when `sector_close` is None; that never blocks `aligned_long`. The column names say 50 and 200 though the lengths come from config.

- [ ] **Step 1: Write the failing tests**

```python
def test_a_strong_riser_against_a_flat_index_is_aligned(make_bars, cfg):
    stock = make_bars(500, seed=1, drift=0.003, vol=0.004)
    index = make_bars(500, seed=2, drift=0.0, vol=0.004)["close"]
    out = trend.features(stock, index, None, cfg["trend"])
    last = out.iloc[-1]
    assert bool(last["aligned_long"]) and last["rs_spy"] > 0 and last["dist_atr"] > 0
    assert out["rs_sector"].isna().all()

def test_warm_up_rows_are_never_aligned(make_bars, cfg):
    stock = make_bars(500, seed=1, drift=0.003)
    out = trend.features(stock, make_bars(500, seed=2)["close"], None, cfg["trend"])
    assert not out["aligned_long"].iloc[:200].any() and out["aligned_long"].dtype == bool

def test_a_faller_is_not_aligned(make_bars, cfg):
    stock = make_bars(500, seed=3, drift=-0.003, vol=0.004)
    out = trend.features(stock, make_bars(500, seed=2)["close"], None, cfg["trend"])
    assert not out["aligned_long"].iloc[-1]

def test_trend_is_causal(make_bars, cfg):
    data = {"s": make_bars(500, seed=1), "i": make_bars(500, seed=2)}
    fn = lambda d: trend.features(d["s"], d["i"]["close"], d["i"]["close"], cfg["trend"])
    trunc = lambda d, cut: {k: causal.truncate_frame(v, cut) for k, v in d.items()}
    causal.assert_causal(fn, data, trunc, data["s"].index[300:], cuts=8)
```

- [ ] **Step 2: Run to verify they fail.** Expected: FAIL.
- [ ] **Step 3: Implement `trend.py`.** Import `factors` the way `research/harness.py` does (the conftest already puts `trade-analyzer` on `sys.path`).
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5: Commit** — `feat(research): per-stock trend features`

---

### Task 6: Signal record and the bull flag

**Files:**
- Create: `trade-analyzer/research/patterns/signals.py`, `trade-analyzer/research/patterns/bull_flag.py`
- Test: `trade-analyzer/tests/research/patterns/test_bull_flag.py`

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) class Signal: date: pd.Timestamp; symbol: str; pattern: str; family: str; side: str; entry_ref: float; invalidation: float; measured_move: float | None; features: dict`
  - `signals.register(name: str, family: str, side: str)` (decorator), `signals.REGISTRY: dict`, `signals.detect(name, symbol, frame, cfg) -> list[Signal]`, `signals.signals_frame(sigs: list[Signal]) -> pd.DataFrame` (one row per signal, features flattened into columns, indexed by nothing, with a `date` column).
  - `bull_flag.detect(symbol, frame, cfg) -> list[Signal]`, registered as `("bull_flag", "continuation", "long")`.

The algorithm, exactly. At bar `t` (integer position), for each flag length `f` from `flag_min_bars` to `flag_max_bars`:

- Flag bars are positions `t-f .. t-1`. The pole top is position `p = t-f-1`.
- `pole_high = high[p]`. Require `pole_high >= max(high[t-f .. t-1])` (the flag never exceeds the pole top).
- `pole_low = min(low[p-pole_max_bars+1 .. p])`, with `pole_low_pos` its position (the latest, on a tie). `pole_bars = p - pole_low_pos + 1`.
- Require `pole_high / pole_low - 1 >= pole_min_pct / 100` and `pole_high > pole_low`.
- `flag_low = min(low[t-f .. t-1])`. `retrace = (pole_high - flag_low) / (pole_high - pole_low)`. Require `retrace <= max_retrace`.
- `boundary = max(high[t-f .. t-1])`.
- Trigger: `close[t] > boundary` and `volume[t] > mean(volume[t-volume_ma .. t-1])`, that mean being positive.

Among the `f` that qualify at `t`, take the one with the largest pole gain; on a tie, the longest flag. After a signal at `t`, no signal for that symbol at `t+1 .. t+cooldown_bars`. Skip any `t` where a needed position is before the start of the data.

`Signal` fields: `entry_ref = close[t]`, `invalidation = flag_low`, `measured_move = pole_high - pole_low`. Features, with these names: `pole_pct` (gain as a percent), `pole_bars`, `retrace`, `flag_bars`, `vol_contraction` (mean flag volume / mean volume over the pole bars), `tightness` (mean true range of the last `tight_bars` flag bars / mean true range of the pole bars), `gap_pct` (`open[t] / close[t-1] - 1`, as a percent).

- [ ] **Step 1: Write the failing tests.** Build the fixture by hand in the test file: `flag_frame()` returns 60 quiet bars at 100 (high 100.5, low 99.5, volume 1000), then a 5-bar pole to a high of 115 (lows rising from 99.5), then 5 flag bars with highs at or below 114 and lows no lower than 110, volume 500, then one trigger bar closing at 116 on volume 3000, then 20 quiet bars at 116.

```python
def test_the_hand_built_flag_fires_once_on_the_trigger_bar(cfg):
    f = flag_frame()
    sigs = bull_flag.detect("AAA", f, cfg)
    assert len(sigs) == 1
    s = sigs[0]
    assert s.date == f.index[70] and (s.pattern, s.family, s.side) == ("bull_flag", "continuation", "long")
    assert s.entry_ref == 116.0 and s.invalidation == 110.0
    assert s.measured_move == pytest.approx(115 - 99.5)
    assert s.features["flag_bars"] == 5 and s.features["retrace"] == pytest.approx(5 / 15.5)
    assert set(s.features) == {"pole_pct", "pole_bars", "retrace", "flag_bars",
                               "vol_contraction", "tightness", "gap_pct"}

def test_no_signal_without_the_volume(cfg):
    f = flag_frame(); f.iloc[70, f.columns.get_loc("volume")] = 400
    assert bull_flag.detect("AAA", f, cfg) == []

def test_no_signal_when_the_flag_retraces_too_far(cfg):
    f = flag_frame(); f.iloc[67, f.columns.get_loc("low")] = 105.0     # retrace 10/15.5 > 0.5
    assert bull_flag.detect("AAA", f, cfg) == []

def test_no_signal_when_the_pole_is_too_small(cfg):
    cfg["bull_flag"]["pole_min_pct"] = 25.0
    assert bull_flag.detect("AAA", flag_frame(), cfg) == []

def test_cooldown_blocks_a_second_trigger(cfg):
    # a second identical pole, flag and trigger starting 4 bars after the first trigger
    assert len(bull_flag.detect("AAA", double_flag_frame(gap=4), cfg)) == 1
    assert len(bull_flag.detect("AAA", double_flag_frame(gap=30), cfg)) == 2

def test_a_flat_halted_stretch_yields_nothing_and_does_not_raise(cfg):
    f = flag_frame(); f.iloc[:] = [100.0, 100.0, 100.0, 100.0, 0.0]
    assert bull_flag.detect("AAA", f, cfg) == []

def test_too_short_a_frame_yields_nothing(cfg, make_bars):
    assert bull_flag.detect("AAA", make_bars(10), cfg) == []

def test_the_detector_is_causal(cfg, make_bars):
    f = make_bars(600, seed=7, drift=0.001, vol=0.02)
    fn = lambda d: signals.signals_frame(bull_flag.detect("AAA", d, cfg))
    causal.assert_causal(fn, f, causal.truncate_frame, f.index[100:], cuts=10)

def test_the_registry_finds_it(cfg):
    assert signals.REGISTRY["bull_flag"].family == "continuation"
    assert signals.detect("bull_flag", "AAA", flag_frame(), cfg)[0].symbol == "AAA"
```

`assert_causal` must accept the empty frame `signals_frame([])` returns (give it a `date` column even when empty).

- [ ] **Step 2: Run to verify they fail.** Expected: FAIL.
- [ ] **Step 3: Implement both modules.** Work on numpy arrays by integer position. The loop over `t` and `f` is acceptable at this size (about 170 stocks, 1,250 bars, 13 lengths).
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5: Commit** — `feat(research): signal record and the bull flag detector`

---

### Task 7: The simulator and the ledger

**Files:**
- Create: `trade-analyzer/research/patterns/simulate.py`
- Test: `trade-analyzer/tests/research/patterns/test_simulate.py`

**Interfaces:**
- Consumes: `Signal`, bar frames, the regime Series, `trend.features` output (for `atr`), `cfg`.
- Produces:
  - `@dataclass(frozen=True) class Entry: date: pd.Timestamp; symbol: str; variant: str; pattern: str | None; entry_ref: float; invalidation: float | None; measured_move: float | None; features: dict`
  - `simulate(entries: list[Entry], bars: dict, trend_by_symbol: dict[str, pd.DataFrame], regime: pd.Series, index_frame: pd.DataFrame, cfg: dict, *, stop_mode: str | None = None, target_mode: str | None = None, one_per_symbol: bool = True) -> tuple[pd.DataFrame, pd.DataFrame]` returning `(ledger, skipped)`.
  - `LEDGER_COLUMNS` (a tuple, in this order): `variant, symbol, pattern, signal_date, entry_date, entry_price, stop, target, exit_date, exit_price, exit_reason, bars_held, shares, r_gross, r_net, ret, index_ret, excess_ret, regime_at_entry, stop_mode, target_mode`, followed by the feature columns sorted by name (trend features prefixed `trend_`, pattern features prefixed `pat_`).
  - `skipped` columns: `variant, symbol, signal_date, reason`.

Rules (design, "Sizing and exits"), with the choices the design left open settled here:

- `e` is the first bar after `entry.date`. None: skip `no_next_bar`.
- Regime at entry is `regime[entry.date]`; NaN or missing: skip `no_regime`. ATR is `trend_by_symbol[symbol]["atr"][entry.date]`; NaN: skip `no_atr`.
- Fill: `open[e] * (1 + bps / 10000)`, where `bps` is `breakout_entry_slippage_bps` when `entry.pattern` is set and `slippage_bps` otherwise.
- Stop mode is the argument, else `cfg["stop"]["mode"]`; an entry with `invalidation is None` always uses `atr`. Stop price: `invalidation`, or `fill - atr_mult * ATR`.
- `open[e] <= stop`: skip `open_below_stop`. This check comes first and guarantees `fill - stop > 0`, so no trade is sized on zero or negative risk. `open[e] - entry_ref > max_gap_atr * ATR`: skip `gap_too_large`.
- Target mode is the argument, else config; an entry with `measured_move is None` always uses `r_multiple`. Target: `fill + r_mult * (fill - stop)`, or `fill + measured_move`.
- `shares = (equity * risk_pct / 100) / (fill - stop)`, a float (no rounding).
- Walk bars from `e`. In each bar, in this order: an open at or below the stop exits at the open (`stop`); a low at or below the stop exits at the stop (`stop`); a high at or above the target exits at the target (`target`). The stop is checked before the target, so a bar touching both is a stop.
- Time limit `n = cfg["time_limit_bars"][regime_at_entry]`; bar `e` is bar 1; with no earlier exit, exit at the close of bar `n` (`time`).
- Flip: on the first close (at or after `e`) where the day's regime is a label different from the entry regime: `hold` does nothing; `tighten_stop` sets the stop to `max(stop, close - tighten_atr * ATR[that day])` from the next bar; `exit` exits at the next bar's open (`flip`).
- Data ends first: exit at the last close (`end_of_data`).
- Exit fill: exit price times `(1 - slippage_bps / 10000)`.
- `r_gross = (exit_price - open[e]) / (fill - stop)` using raw prices; `r_net = ((exit_fill - fill) * shares - 2 * commission_per_share * shares) / (equity * risk_pct / 100)`. `ret = exit_fill / fill - 1`.
- `index_ret`: the index's open on `entry_date` to its close on `exit_date` (its open when the exit reason is `flip` or the stock exited at its open), minus 1. `excess_ret = ret - index_ret`.
- `one_per_symbol`: entries are processed in date order; an entry dated on or before the exit date of that symbol's open trade is skipped `already_open`.
- The ledger is sorted by `entry_date`, then `symbol`, with a fresh integer index.

- [ ] **Step 1: Write the failing tests.** Use tiny hand-built frames (10 to 30 bars) so every expected number is computed in the test. Each test names one rule:

```python
def test_fills_next_open_with_breakout_slippage_and_sizes_by_risk(...)
    # open[e]=100, breakout bps 15 -> fill 100.15 ; ATR 2, atr_mult 2 -> stop 96.15 ; equity 100000, risk 0.5% -> $500 ; shares = 500/4
def test_a_bar_touching_stop_and_target_is_a_stop(...)
def test_a_gap_through_the_stop_fills_at_the_open(...)
def test_target_hit_returns_about_two_r_gross_and_less_net(...)
def test_time_limit_exits_at_the_close_of_bar_n_by_entry_regime(...)     # 20 in trend_up_quiet, 10 in range
def test_pattern_stop_mode_uses_the_invalidation_level(...)
def test_measured_move_target_mode(...)
def test_flip_hold_tighten_and_exit(...)                                 # three runs on one frame
def test_index_return_and_excess_are_matched_to_the_window(...)
def test_one_open_trade_per_symbol(...)                                  # second entry skipped: already_open
def test_ledger_columns_and_sort_order(...)                              # list(ledger.columns)[:21] == list(LEDGER_COLUMNS)

@pytest.mark.parametrize("case, reason", [
    ("signal_on_last_bar", "no_next_bar"), ("regime_nan", "no_regime"), ("atr_nan", "no_atr"),
    ("open_below_stop", "open_below_stop"), ("gap_up_three_atr", "gap_too_large"),
    ("invalidation_above_open", "open_below_stop"), ("atr_zero", "open_below_stop")])
def test_skips_are_recorded_with_a_reason(case, reason): ...
```

Every test asserts exact values with `pytest.approx`, and that `skipped` and `ledger` together account for every entry passed in.

- [ ] **Step 2: Run to verify they fail.** Expected: FAIL.
- [ ] **Step 3: Implement `simulate.py`.**
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5: Commit** — `feat(research): trade simulator and ledger`

---

### Task 8: Variants and the matched control

> **Superseded in part (2026-12-12):** the control rules below were replaced after
> the branch review. The design's "Validation" section is current: other stocks on
> the same date, not other days in the same stock.

**Files:**
- Create: `trade-analyzer/research/patterns/variants.py`
- Test: `trade-analyzer/tests/research/patterns/test_variants.py`

**Interfaces:**
- Consumes: `Entry`, `simulate`, `Signal`, the trend frames, the regime Series.
- Produces:
  - `VARIANTS = ("pattern_only", "trend_only", "regime_trend", "all_three")`
  - `entries_for(variant: str, signals_by_symbol: dict[str, list[Signal]], trend_by_symbol: dict, regime: pd.Series, cfg) -> list[Entry]`
  - `eligible_control_days(trade: pd.Series, trend_frame: pd.DataFrame, regime: pd.Series, signal_dates: list[pd.Timestamp], frame: pd.DataFrame, cfg) -> list[pd.Timestamp]`
  - `control_sets(ledger: pd.DataFrame, bars, trend_by_symbol, regime, signals_by_symbol, index_frame, cfg) -> pd.DataFrame` with one row per draw: `draw, n, mean_r_net, mean_excess_ret, dropped`.

Entry rules: `pattern_only` is every signal; `trend_only` is each date where `aligned_long` is True and was False on the previous bar (`pattern=None`, `invalidation=None`, `measured_move=None`, `entry_ref` that day's close); `regime_trend` is the same with `regime[date]` in `allowed_long`; `all_three` is each signal whose date has `aligned_long` True and regime allowed. Each entry's `features` holds the trend row (prefixed `trend_`) and, for a pattern entry, the signal's features (prefixed `pat_`).

Control rules (design, "Validation"): a day is eligible for a trade when it is in the trade's symbol, in the same calendar year as the trade's `signal_date`, has `aligned_long` True and an allowed regime, is more than `cooldown_bars` bars from every signal date of that symbol, is outside `[signal_date, exit_date]`, and is not the frame's last bar. No eligible day: widen to the previous and next calendar year. Still none: the pair is dropped for that draw and counted. One `default_rng(cfg["control"]["seed"])` serves all draws; the outer loop is the draw, the inner loop is the ledger in its own order; each pick is `rng.choice` over the sorted eligible days. Each control trade is simulated alone (`one_per_symbol=False`, `stop_mode="atr"`, target and flip from config), as a no-pattern entry.

- [ ] **Step 1: Write the failing tests**

```python
def test_trend_only_enters_on_the_flip_to_aligned_not_every_aligned_day(...)
def test_regime_trend_drops_flips_outside_the_allowed_regimes(...)
def test_all_three_keeps_only_gated_signals_and_pattern_only_keeps_all(...)
def test_entry_features_carry_both_prefixes(...)
def test_eligible_days_exclude_the_holding_window_and_the_cooldown_band(...)
def test_eligible_days_widen_to_adjacent_years_then_drop(...)
def test_control_sets_are_reproducible_and_sized(...)
    # two calls give identical frames ; len == cfg["control"]["draws"] ; a different seed gives a different frame
def test_control_trades_use_the_atr_stop_and_no_pattern_slippage(...)
```

- [ ] **Step 2: Run to verify they fail.** Expected: FAIL.
- [ ] **Step 3: Implement `variants.py`.**
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5: Commit** — `feat(research): ablation variants and the matched control`

---

### Task 9: The purge helper in `shared/ml`

**Files:**
- Modify: `shared/ml/walkforward.py`
- Test: `shared/tests/test_ml_purge.py`

**Interfaces:**
- Produces: `purge(train: list[int], test_start, end_of) -> list[int]`: the indices `i` of `train` whose `end_of(i)` is strictly before `test_start`, order kept. Added to `__all__`. Slice 1 does not call it; slice 4 does.

- [ ] **Step 1: Write the failing test**

```python
from shared.ml.walkforward import purge

def test_purge_drops_training_items_that_end_inside_the_test_window():
    ends = {0: 5, 1: 9, 2: 10, 3: 14}
    assert purge([0, 1, 2, 3], 10, ends.__getitem__) == [0, 1]

def test_purge_keeps_order_and_accepts_dates():
    import datetime as dt
    ends = [dt.date(2026, 1, d) for d in (3, 20, 5)]
    assert purge([2, 0, 1], dt.date(2026, 1, 10), lambda i: ends[i]) == [2, 0]
```

- [ ] **Step 2: Run to verify it fails** — `$PY -m pytest shared/tests/test_ml_purge.py -q` from the repo root. Expected: FAIL.
- [ ] **Step 3: Implement `purge`.**
- [ ] **Step 4: Run** `$PY -m pytest shared/tests -q -k "ml"`. Expected: PASS.
- [ ] **Step 5: Commit** — `feat(ml): purge training items that overlap the test window`

---

### Task 10: Metrics, verdict, trial log and the regime plot

**Files:**
- Create: `trade-analyzer/research/patterns/report.py`
- Test: `trade-analyzer/tests/research/patterns/test_report.py`

**Interfaces:**
- Produces:
  - `metrics(ledger: pd.DataFrame) -> dict` with keys `n, win_rate, avg_r, expectancy_r, max_drawdown_r, mean_ret, mean_excess_ret`. A win is `r_net > 0`. `avg_r` is the mean of `r_gross`; `expectancy_r` the mean of `r_net`. `max_drawdown_r` is the largest peak-to-trough fall of cumulative `r_net` ordered by `exit_date` then `symbol`, as a positive number. An empty ledger gives `n = 0` and None for the rest.
  - `by_group(ledger, column) -> dict[str, dict]` (`metrics` per value of `column`); used with `regime_at_entry` and with the exit year.
  - `verdict(all_three: dict, controls: pd.DataFrame, vcfg: dict) -> dict` with `checks` (`positive_expectancy`, `positive_excess`, `beats_control`, `enough_trades`, each a bool), `control_threshold` (the `control_percentile` of `controls["mean_r_net"]`), and `adds_edge` (all four).
  - `ledger_hash(ledger) -> str`: sha256 of `ledger.to_csv(index=False, float_format="%.10g", lineterminator="\n")`.
  - `append_trial(path: Path, record: dict) -> None` (one JSON line, keys sorted), `count_trials(path: Path) -> int` (0 when the file is missing).
  - `render_report(run: dict) -> str` (Markdown). `run` keys: `meta` (the snapshot's), `config_hash`, `git_commit`, `trials_before`, `variants` (`{name: {"primary": metrics, "by_regime": ..., "by_year": ..., "skipped": {reason: count}}}`), `secondary` (the same for the pattern-stop and measured-move rows), `controls` (the frame), `verdict`, `ledger_hashes`.
  - `regime_plot_html(index_close: pd.Series, regime: pd.Series) -> str`: one self-contained HTML page with an inline SVG polyline of the index, one coloured band per run of a label, a legend, and a table of days per label per year.

The report's first lines must state: the source, the fetch date, symbols returned of requested, the adjustment, and, when `survivorship_free` is False, this sentence: "These figures are an upper bound: the universe holds only stocks that survived." The verdict line reads "The bull flag adds edge on the primary run." or "No measured edge on the primary run.", followed by the four checks.

- [ ] **Step 1: Write the failing tests**

```python
def test_metrics_on_a_known_ledger():
    led = ledger(r_net=[1.0, -1.0, 2.0, -0.5], r_gross=[1.1, -0.9, 2.1, -0.4],
                 excess=[0.02, -0.01, 0.03, 0.0], exit=["2026-01-05", "2026-01-06", "2026-01-07", "2026-01-08"])
    m = report.metrics(led)
    assert m["n"] == 4 and m["win_rate"] == 0.5
    assert m["expectancy_r"] == pytest.approx(0.375) and m["avg_r"] == pytest.approx(0.475)
    assert m["max_drawdown_r"] == pytest.approx(1.0) and m["mean_excess_ret"] == pytest.approx(0.01)

def test_metrics_of_an_empty_ledger():
    m = report.metrics(ledger(r_net=[], r_gross=[], excess=[], exit=[]))
    assert m["n"] == 0 and m["expectancy_r"] is None

@pytest.mark.parametrize("change, key", [
    ({"expectancy_r": -0.01}, "positive_expectancy"), ({"mean_excess_ret": -0.001}, "positive_excess"),
    ({"n": 99}, "enough_trades"), ({"expectancy_r": 0.10}, "beats_control")])
def test_each_check_can_fail_the_verdict_alone(change, key):
    good = {"n": 150, "expectancy_r": 0.40, "mean_excess_ret": 0.01}
    controls = pd.DataFrame({"mean_r_net": np.linspace(0.0, 0.2, 200)})
    vcfg = {"min_trades": 100, "control_percentile": 95.0}
    assert report.verdict(good, controls, vcfg)["adds_edge"] is True
    v = report.verdict({**good, **change}, controls, vcfg)
    assert v["checks"][key] is False and v["adds_edge"] is False

def test_ledger_hash_changes_with_one_value_and_not_with_a_reload(tmp_path): ...
def test_trial_log_appends_and_counts(tmp_path): ...
def test_report_states_the_upper_bound_and_the_verdict(): ...
    # "upper bound" in text when survivorship_free is False, absent when True ; "No measured edge" present for a failing verdict
def test_regime_plot_is_self_contained():
    html = report.regime_plot_html(close, labels)
    assert "<svg" in html and "http" not in html and "<script" not in html
    for label in regime.LABELS: assert label in html
```

- [ ] **Step 2: Run to verify they fail.** Expected: FAIL.
- [ ] **Step 3: Implement `report.py`.**
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5: Commit** — `feat(research): metrics, verdict, trial log and regime plot`

---

### Task 11: The command line, end to end, and the docs

**Files:**
- Create: `trade-analyzer/research/patterns/run.py`
- Modify: `trade-analyzer/CLAUDE.md` (a short "Pattern research pipeline" section: what it is, the three commands, that it is never imported by a service, links to the design and this plan)
- Modify: `docs/CHANGELOG.md` (one dated entry)
- Test: `trade-analyzer/tests/research/patterns/test_run.py`

**Interfaces:**
- Consumes: everything above; `research.universe.EXPANDED` and `SECTOR_ETFS`.
- Produces: `main(argv: list[str] | None = None, *, source: BarSource | None = None, out_dir: Path | None = None, universe: dict[str, str] | None = None) -> int`, with subcommands:
  - `fetch`: builds the snapshot for the universe's symbols plus the index symbol plus the sector ETFs, saves it to `out_dir` (default `PATTERN_LAB_DATA`), prints the meta. Returns 1 when the index symbol was dropped.
  - `regime-plot [--snapshot PATH]`: writes `regime.html`.
  - `ablation [--snapshot PATH]`: runs the four variants on the primary run, the pattern variants again with `stop_mode="pattern"` and with `target_mode="measured_move"` (secondary rows), the control sets for `all_three`, then writes `ledger-<variant>.csv`, `controls.csv`, `report.md`, and appends one line to `trials.jsonl`. Returns 0 whatever the verdict.

The index and the sector ETFs are kept out of the stock set: stocks are the universe's keys; breadth, signals and trades use stocks only. The trial record holds: `time` (ISO), `git_commit` (from `git rev-parse HEAD`, or `"unknown"`), `config_hash`, `snapshot_key`, and per variant `n`, `expectancy_r`, `mean_excess_ret`, plus `adds_edge`.

- [ ] **Step 1: Write the failing tests.** A `FakeSource` over seeded `make_bars` frames for six made-up stocks, `SPY` and one sector ETF, with a universe of those six.

```python
def test_fetch_then_ablation_writes_everything(tmp_path, cfg_file):
    assert run.main(["fetch"], source=fake, out_dir=tmp_path, universe=UNI) == 0
    assert run.main(["ablation"], out_dir=tmp_path, universe=UNI) == 0
    for name in ("report.md", "controls.csv", "trials.jsonl", "ledger-all_three.csv",
                 "ledger-pattern_only.csv", "ledger-trend_only.csv", "ledger-regime_trend.csv"):
        assert (tmp_path / name).exists()
    text = (tmp_path / "report.md").read_text(encoding="utf-8")
    assert "upper bound" in text and "primary run" in text

def test_two_runs_give_the_same_ledger_and_log_two_trials(tmp_path):
    run.main(["fetch"], source=fake, out_dir=tmp_path, universe=UNI)
    run.main(["ablation"], out_dir=tmp_path, universe=UNI)
    first = (tmp_path / "ledger-all_three.csv").read_bytes(); c1 = (tmp_path / "controls.csv").read_bytes()
    run.main(["ablation"], out_dir=tmp_path, universe=UNI)
    assert (tmp_path / "ledger-all_three.csv").read_bytes() == first
    assert (tmp_path / "controls.csv").read_bytes() == c1
    assert report.count_trials(tmp_path / "trials.jsonl") == 2

def test_every_ledger_row_has_regime_features_and_index_return(tmp_path): ...
    # no NaN in regime_at_entry, index_ret, excess_ret ; trend_ columns present ; pat_ columns present in ledger-all_three

def test_fetch_fails_when_the_index_is_missing(tmp_path):
    assert run.main(["fetch"], source=fake_without_spy, out_dir=tmp_path, universe=UNI) == 1

def test_regime_plot_writes_a_page(tmp_path): ...

def test_the_package_imports_nothing_from_services_or_webgui():
    import pathlib, re
    root = pathlib.Path(run.__file__).parent
    for p in root.glob("*.py"):
        assert not re.search(r"^\s*(from|import)\s+(services|webgui)\b", p.read_text(encoding="utf-8"), re.M), p.name

def test_no_threshold_literal_shadows_the_config():
    # every key of config.DEFAULTS is read somewhere in the package source
    root = pathlib.Path(run.__file__).parent
    src = "".join(p.read_text(encoding="utf-8") for p in root.glob("*.py"))
    for table, keys in config.DEFAULTS.items():
        for key in keys: assert f'"{key}"' in src, f"{table}.{key} is never read"
```

- [ ] **Step 2: Run to verify they fail.** Expected: FAIL.
- [ ] **Step 3: Implement `run.py`.** Put the repo root and `trade-analyzer` on `sys.path` at the top, as `research/harness.py` does, so it runs as a script.
- [ ] **Step 4: Run every suite this plan touched**

Run: `cd trade-analyzer && $PY -m pytest tests -q` — Expected: PASS, no new skips.
Run: `cd webgui && $PY -m pytest tests/test_config_schema.py -q` — Expected: PASS.
Run from the repo root: `$PY -m pytest shared/tests -q` and `$PY -m pytest tests -q` — Expected: PASS (this covers the CI-row, CLAUDE.md size and backup-list tests).
If `tests/test_ci_covers_every_suite.py` fails, add the row it names.

- [ ] **Step 5: Commit** — `feat(research): pattern pipeline command line, end to end`

---

### Task 12: The first real run (needs the operator)

- [ ] **Step 1:** Merge to `main`, push, and promote with `tools/promote.sh`, at a time the promote-timing rule allows. Research code changes no service; say so in the promote note.
- [ ] **Step 2:** On the box, outside the scan windows and with the stack's `.env` loaded: `python trade-analyzer/research/patterns/run.py fetch`. Read the printed meta: symbols returned, any dropped and why, the first date.
- [ ] **Step 3:** `python trade-analyzer/research/patterns/run.py regime-plot`, and look at the page: the labels should match the known character of 2022 (down) and 2023 to 2024 (up).
- [ ] **Step 4:** `python trade-analyzer/research/patterns/run.py ablation`. This is trial 1.
- [ ] **Step 5:** Hand `report.md` to the operator with the verdict line, the trade counts, and the data facts from Task 0. Do not change any config value and rerun before the operator has read it.

---

## Not in this plan

Slices 2 to 4 of the design (more patterns and shorts, volume profiles, the expectancy table) and the bought-data source. Each gets its own design and plan after slice 1's report.
