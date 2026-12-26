# Gamma regime factor in the scalp's chance: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let the 15-minute calls' chance of target read whether dealer net gamma is negative or positive, at midday and in the afternoon.

**Architecture:** Two new factors, `regime:midday` and `regime:afternoon`, built in `scalp_prob_features.factors`, the one function the weekly fit and the live chance share. Their weights start at 0 and are learned by the existing fit. A switch in `config/scalp.toml` turns them off at the next refit.

**Tech stack:** Python, numpy (`shared/ml`), NiceGUI page helpers, pytest.

**Spec:** [2026-10-25-scalp-gamma-regime-study-design.md](2026-10-25-scalp-gamma-regime-study-design.md), section 4. Result that allows it: [scalp-regime-study.md](../reference/scalp-regime-study.md).

**Status:** approved and built 2026-12-26.

## What was measured first (2026-12-26)

The declared factor, that one form only, on a copy of prod's 2026-12-25 `scalp.db`: 225 days
of calls, 39 weeks scored walk-forward, 76 to 77 days with a regime reading. "Gain" is the
Brier score without the factor minus the score with it, so positive is better. The brackets
are 95% ranges from resampling whole days.

| Trade | Afternoon gain | Midday gain | Every scored call |
|---|---|---|---|
| Long, with the move | +0.0004 [-0.0026, +0.0032] | -0.0005 [-0.0031, +0.0021] | 0.0000 |
| Long, against the move | +0.0005 [-0.0020, +0.0028] | -0.0006 [-0.0017, +0.0006] | 0.0000 |
| Credit, with the move | -0.0007 [-0.0019, +0.0004] | +0.0012 [-0.0018, +0.0043] | +0.0001 |
| Credit, against the move | -0.0011 [-0.0031, +0.0008] | -0.0004 [-0.0015, +0.0007] | -0.0001 |

- **No measurable gain in accuracy on unseen weeks.** Every range above includes 0.
- **This check could not have shown one.** A 7-point gap in win rate, known perfectly, is
  worth about 0.0012 of Brier score. The ranges are about twice that wide, and the page's
  "beats the usual rate" line needs 0.005. More months will not settle it soon.
- **It would not turn that line to yes.** For the long trade with the move the chance scores
  slightly worse than the usual rate today (0.2429 against 0.2424), and still would.
- **What it changes on screen.** The shown chance for that trade moves by a median of 3.1
  points, at most 4.9, on calls with a reading. Fitted on all the history, not on unseen
  weeks: positive-gamma afternoons won 32.7%; the chance shows 39.2% without the factor and
  35.2% with it.
- **The weights are learned, not assumed** (data share 0.93 to 0.96).
- **Credit trades are the weak spot.** The study passed on long options only. Over the
  study's sessions the credit trade against the move scored slightly worse with the factor
  (-0.0007, range -0.0013 to -0.0001), one of many cuts looked at.

The design says this score is "for the record, not a gate". The case for the factor is the
declared study, not this table.

## Global constraints

- Only `midday` and `afternoon` get a factor. Morning and the 08:36 call get none.
- +1 is negative net gamma, -1 positive. A gap, or a slot in another block, is `None`, which scales to 0.
- Never multiplied by the call's direction. Never rescaled. Prior 0, wide spread (`prior_sd.wide`, 1.0).
- The gap rule is `scalp_regime_study.regime_of`'s; do not write a second one.
- All four trades' models get it, each learning its own weight.
- A call already published keeps its chance. No glance-table change.
- Nothing imports from `compute`. Every tunable is in `config/scalp.toml` and `webgui/config_schema.py`.

**One change from the design:** no `[prob.priors] regime_<block>` key and no
`UNSIGNED_FACTORS` set. The fit already gives an unlisted factor a prior of 0
(`priors.get(n, 0.0)`, as the price and time-of-day factors do), and 0 negated is 0. A
listed prior would also put a dead regime row in the 08:36 model, which must not have one.

**Checked:** a stale matrix never reaches the snapshot (`scalp_confirm.snapshot` drops its
values), so `_dealer` needs no change. Commit `3d613ee` (`morning_fitted`) is still unmerged
on `claude/options-scalping-app-291aad`; it changes only the 08:36 call, so it does not block
this, but it touches three of the same files.

## Review focus

1. A model stored before this change meets a live call that carries the new factors: same chance as before, no regime row. (Task 2)
2. The switch is off while the newest model still has regime weights: the push is 0, never an error. (Task 2)
3. A backfilled snapshot (`sources.matrix.state == "backfill"`) must count as a reading in training. (Task 1)
4. A midday call must not list an afternoon row. (Task 3)
5. `$SPX` in the snapshot and `SPX` in the call are the same symbol. (Task 1)

---

### Task 1: The factor and its switch

**Files:**
- Modify: `services/options_svc/scalp_prob_features.py`, `shared/scalp_config.py`, `config/scalp.toml` (`[prob]`), `webgui/config_schema.py` (beside `prob.show`)
- Test: `services/options_svc/tests/test_scalp_prob_features.py`, `shared/tests/test_scalp_config.py`

**Interfaces:**
- Consumes: `scalp_regime_study.regime_of(snapshot, symbol, *, allow_backfill=False) -> "negative" | "positive" | None`
- Produces: `scalp_config.prob_regime_factor() -> bool`; `scalp_prob_features.REGIME_BLOCKS = ("midday", "afternoon")`; `scalp_prob_features.regime_factors(snapshot, symbol, slot) -> dict` with keys `regime:midday`, `regime:afternoon`

- [ ] **Step 1: Write the failing tests**

```python
def _regime_snap(net_gex, name="$SPX", state="ok", age=1.0):
    snap = _snap({name: _row(net_gex=net_gex)})
    snap["sources"] = {"matrix": {"state": state, "age_min": age}}
    return snap


def test_regime_reads_only_the_calls_own_block():
    neg = _regime_snap(-1.0e9)
    assert pf.regime_factors(neg, "SPX", "13:06") == {"regime:midday": None, "regime:afternoon": 1.0}
    assert pf.regime_factors(neg, "SPX", "10:51") == {"regime:midday": 1.0, "regime:afternoon": None}
    assert pf.regime_factors(neg, "SPX", "09:06") == {"regime:midday": None, "regime:afternoon": None}
    assert pf.regime_factors(_regime_snap(1.0e9), "SPX", "13:06")["regime:afternoon"] == -1.0


@pytest.mark.parametrize("snap", [None, _regime_snap(0), _regime_snap(-1e9, state="stale"),
                                  _regime_snap(-1e9, age=99.0)])
def test_regime_gap_is_none(snap):
    assert pf.regime_factors(snap, "SPX", "13:06")["regime:afternoon"] is None


def test_regime_counts_a_backfilled_reading():
    assert pf.regime_factors(_regime_snap(-1e9, state="backfill"), "SPX", "13:06")["regime:afternoon"] == 1.0


def test_regime_is_not_signed_by_direction_and_never_in_the_morning_call():
    snap = _regime_snap(-1.0e9)
    up, down = (pf.factors("intraday", "SPX", "13:06", d, {}, {}, snap, 10.0, 500.0) for d in (1, -1))
    assert up["regime:afternoon"] == down["regime:afternoon"] == 1.0
    out = pf.factors("morning", "SPX", "08:36", 1, {}, {}, snap, 10.0, 500.0)
    assert not any(k.startswith("regime:") for k in out)


def test_regime_is_wide_and_never_rescaled():
    assert pf.is_wide("regime:midday")
    assert pf.scaled({"regime:midday": -1.0, "regime:afternoon": None}, {}) == {
        "regime:midday": -1.0, "regime:afternoon": 0.0}


def test_the_switch_leaves_the_factor_out(monkeypatch):
    monkeypatch.setattr(scalp_config, "prob_regime_factor", lambda: False)
    out = pf.factors("intraday", "SPX", "13:06", 1, {}, {}, _regime_snap(-1e9), 10.0, 500.0)
    assert not any(k.startswith("regime:") for k in out)
```

In `test_scalp_config.py`, test `prob_regime_factor` through a temporary TOML file as the other `[prob]` accessors are: missing key `True`; `false` reads `False`; `"no"` and `0` read `True`.

- [ ] **Step 2: Run them.** `pytest services/options_svc/tests/test_scalp_prob_features.py -q`. Expected: FAIL, no attribute `regime_factors`.
- [ ] **Step 3: Implement.** `regime_factors` calls `regime_of(..., allow_backfill=True)`; `factors` adds its result for `kind != "morning"` when the switch is on; add `"regime:"` to `WIDE` and both names to `DISCRETE`. Config: `regime_factor = true` in `[prob]`, its default, an accessor shaped like `prob_show`, and a `bool` field labelled "Use the dealer gamma regime" with the help text "Whether the 15-minute calls' chance reads negative or positive dealer gamma, at midday and in the afternoon. Takes effect at the next weekly refit."
- [ ] **Step 4: Run** the two files plus `webgui/tests/test_config_schema.py`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(scalp): the gamma regime as a factor of the 15-minute calls' chance`

### Task 2: The fit, the live chance and the record

**Files:**
- Modify: `services/options_svc/scalp_prob_fit.py` (`refit`)
- Test: `services/options_svc/tests/test_scalp_prob_fit.py`, `services/options_svc/tests/test_scalp_prob.py`

**Interfaces:**
- Consumes: Task 1's factor names
- Produces: `scalp_prob_fit.regime_check(rows, role, priors, prior_sd, with_brier) -> dict` returning `{"with": float | None, "without": float | None}`

- [ ] **Step 1: Write the failing tests**

```python
def test_regime_weight_is_learned_and_keeps_its_sign_for_both_long_trades():
    # 120 days: negative gamma wins 70%, positive 30%, the same for each long trade
    rows = _regime_rows(days=120, win_negative=0.7, win_positive=0.3)
    for role in ("long_with", "long_against"):
        model = scalp_prob_fit.fit(rows, role, "intraday", priors(), prior_sd())
        assert model.weights["regime:afternoon"] > 0.4
        assert model.data_share["regime:afternoon"] > 0.5


def test_regime_check_scores_the_same_rows_without_the_factor():
    rows = _regime_rows(days=120, win_negative=0.7, win_positive=0.3)
    scored = scalp_prob_fit.walk_forward(rows, "long_with", "intraday", priors(), prior_sd())
    got = scalp_prob_fit.regime_check(rows, "long_with", priors(), prior_sd(), scored["brier"])
    assert got["with"] == scored["brier"] < got["without"]
    assert "regime:afternoon" in rows[0].factors          # the caller's rows are untouched
```

`_regime_rows` is a new helper in that file: afternoon `intraday` rows of weight 1, one per day for each long trade, `factors={"regime:midday": None, "regime:afternoon": 1.0 or -1.0}` alternating by day.

In `test_scalp_prob.py`: an intraday model without regime weights gives the identical probability whether or not the snapshot has a regime reading, and no `regime:` push; a model with them and the switch off gives a finite probability and a push of 0.

- [ ] **Step 2: Run them.** Expected: `regime_check` missing. The weight and old-model tests may already pass from Task 1: they pin behaviour the fit gives for free.
- [ ] **Step 3: Implement.** `regime_check` copies each row without its `regime:` factors and runs `walk_forward` once. `refit` calls it for `intraday`, `long_with` and `long_against` only, when the switch is on, after `_body`, and logs one INFO line per trade. A failure in it is counted with `_degrade.degraded("options.scalp_prob", detail="regime_check")` and never stops the refit storing its models.
- [ ] **Step 4: Run** every `test_scalp_prob*` file. Expected: PASS, with `test_scalp_prob_fit_golden.py` and its fixture unchanged.
- [ ] **Step 5: Time a full `refit` on a copy of `scalp.db`** and note it in the commit. Building the 15-minute rows took 299 s on the PC, and each walk-forward about 65 s with four running at once; the two extra ones are the added cost.
- [ ] **Step 6: Commit** `feat(scalp): log the chance's score with and without the gamma regime`

### Task 3: The page, the manuals and the record

**Files:**
- Modify: `webgui/pages/options/scalp.py` (`_push_label`, `push_rows`), `webgui/page_help.py`, `docs/manuals/{technical-reference,user-guide,reference-guide,api-reference}/*.md`, `docs/webgui-routes.md`, `docs/CHANGELOG.md`, `CLAUDE.md` (the chance-of-target sentence), the design's status line
- Test: `webgui/tests/test_scalp_page.py`

**Interfaces:**
- Consumes: pushes `{"factor": "regime:afternoon", "reading": 1.0 | -1.0 | None, ...}` and the call's `block:` pushes

- [ ] **Step 1: Write the failing test**

```python
def test_the_regime_row_reads_in_words_and_only_for_its_block():
    def rows(reading):
        return {r["factor"]: r for r in scalp.push_rows(_chance(pushes=[
            _push("block:midday", 0.0, 0.0), _push("block:afternoon", 1.0, 0.4),
            _push("regime:midday", None, 0.0), _push("regime:afternoon", reading, 2.5)]))}
    assert rows(1.0)["Dealer gamma (afternoon)"]["reading"] == "negative: moves run"
    assert rows(-1.0)["Dealer gamma (afternoon)"]["reading"] == "positive: price held"
    assert rows(None)["Dealer gamma (afternoon)"]["reading"] == scalp._fmt.NO_READING
    assert "Dealer gamma (midday)" not in rows(1.0)
```

Add both names to the factor list in `test_no_factor_label_is_a_raw_key_for_either_call_kind`.

- [ ] **Step 2: Run it.** Expected: FAIL.
- [ ] **Step 3: Implement.** A regime row whose block's `block:` push does not read 1 is left out, so a morning call lists neither.
- [ ] **Step 4: Write the text.** Technical Reference: a factor row, the prior table and the wide-spread list. API Reference: the two factor names. User Guide, Reference Guide and page help, one sentence each: negative dealer gamma has gone with longer moves at midday and in the afternoon, so it raises both long trades' chance whichever way the call points; it is a gap in win rate, not a profit. Rebuild with `docs/manuals/build_docs.py`.
- [ ] **Step 5: Run** the options service, shared, repo-level and web suites in parallel parts, then ruff.
- [ ] **Step 6: Look at the page** in the local harness: one midday and one morning call with stored models. The midday section shows one Dealer gamma row, the morning section none.
- [ ] **Step 7: Commit** `feat(scalp): show the gamma regime among what moved the chance`

---

## After it is promoted

Nothing changes until the next refit, on Saturday, or the `scalp_prob_refit` command: stored models have
no regime weight. Read the refit's log line and one afternoon call the following session. To
undo it, turn the switch off and refit; older versions are never deleted.
