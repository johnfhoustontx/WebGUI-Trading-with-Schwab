# Plotly charts, releases 0 and 1: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Land the shared Plotly kit, prove Plotly on production's NiceGUI version, and move Dealer Positioning (five charts) from Highcharts to Plotly.

**Architecture:** Pages build plain-dict Plotly figures in pure functions and draw them through one kit module, `webgui/pages/plot_kit.py`, which is the only place NiceGUI's Plotly element is created. Dealer Positioning's new builders live in `webgui/pages/options/gamma_plot.py` and reuse the page's existing pure transforms; the Highcharts builders they replace are deleted in the same release.

**Tech Stack:** Python 3.11, NiceGUI 4.2 (its bundled plotly.js 4.x, through `nicegui.elements.plotly.Plotly`), pytest. No `plotly` Python package.

**Spec:** `docs/plans/2026-12-24-plotly-charts-design.md` (approved 2026-12-24). Read it first.

**Scope of this plan:** the design's releases 0 and 1 only. Releases 2 to 7 each get their own plan, written after the one before it has shipped, because release 0 can stop the whole migration and release 1 fixes the kit's final shape.

## Global Constraints

- Tier 1 only: no service, bus payload or stored data changes. No new dependency; no new import outside the Tier-1 allow-list in `CLAUDE.md`.
- Figures are plain dicts `{"data": [...], "layout": {...}}`. The kit adds `config`. `config` is ONE module constant: NiceGUI rebuilds the plot whenever `config` changes.
- The Plotly element is created only in `plot_kit.py`.
- Colours: `gamma.palette` values and the theme's `POS_HEX` / `NEG_HEX`. No new hex literal on the Dealer Positioning page.
- `gamma.render`'s size (`webgui/tests/test_render_size.py`) may only go down.
- A builder never writes to a figure or a list it was handed (`gamma_shared_fig`, `read_shared`).
- `gamma_plot.py` does `from . import gamma as _g` and reads `_g.<name>` only inside functions: `gamma` imports `gamma_plot`, so a module-level read would hit a half-built module.
- Speed: Dealer Positioning must repaint faster than on Highcharts. Website first visit must not grow by more than 1 MB compressed; if it does, stop and return to the owner.
- A page is never shipped with one panel on each library.
- Tests run from `webgui/` with the lock venv made in Task 1: `<LOCKVENV>\Scripts\python.exe -m pytest tests\<file> -q`. The shared `.venv` is behind the lock and fails about 190 webgui tests on clean `main`: do not use it to judge a result.
- Compare the failing SET against `main`, never a count. Write test files with the editor, never a heredoc.
- Commit messages end with the attribution line the session gives. Do not merge, push or promote: those are the owner's.

## Review Focus

1. A session whose every cell is zero or missing (Schwab sent no Greeks): the heatmap builder returns a drawable figure with an empty grid and does not raise. Test in Task 5.
2. An unevenly spaced strike ladder ($NDX, 5-wide among 10-wide): the grid sent to Plotly is evenly spaced. Test in Task 5.
3. A level track or spot path with gaps (`None`): later points keep their column. Test in Task 5.
4. A figure handed out by `gamma_shared_fig` is drawn in two tabs: `plot_kit.set_figure` does not write into it. Test in Task 2.
5. A view change (Gamma to Charm) leaves no level line, colour scale or trace from the previous view. Browser check in Task 7, because it is Plotly's behaviour, not ours.

## File structure

| File | Responsibility |
|---|---|
| Create `webgui/pages/plot_kit.py` | The Plotly element, the one `CONFIG`, the dark base layout, level lines, the two line-splitting helpers |
| Create `webgui/tests/test_plot_kit.py` | Kit unit tests and the "only the kit creates the element" guard |
| Create `webgui/pages/options/gamma_plot.py` | Dealer Positioning's five Plotly figure builders |
| Create `webgui/tests/test_gamma_plot.py` | Their tests (the figure-content tests ported from `test_options_gamma.py`, `test_gamma_well.py`, `test_gamma_ridge.py`, `test_gamma_forward.py`) |
| Modify `shared/gamma_heat_config.py`, `config/gamma_heat.toml`, `webgui/config_schema.py` | The `[plot] blend` key |
| Modify `webgui/pages/options/gamma.py` | Draw through the kit; delete the Highcharts builders and their workarounds |
| Modify `tools/plotly_heatmap_trial.py` | Becomes the look-check page for Tasks 1 and 4; deleted in release 7 |
| Modify manuals, `page_help.py`, `docs/CHANGELOG.md`, `docs/webgui-routes.md`, `CLAUDE.md` | Task 8 |

---

## Release 0

### Task 1: Prove Plotly on production's NiceGUI version (gate)

No app code changes. The result decides whether anything else in this plan is built.

**Files:**
- Modify: `docs/plans/2026-12-24-plotly-charts-design.md` (append a "Release 0 findings" section)

- [ ] **Step 1: Make the lock venv.** `py -3.11 -m venv C:\Users\john_\venvs\webgui-lock`, then `pip install -r requirements.lock`. If a pin has no Windows wheel, install the rest and note which pin was skipped. This path is `<LOCKVENV>` everywhere below.
- [ ] **Step 2: Confirm versions.** `<LOCKVENV>\Scripts\python.exe -c "import nicegui; print(nicegui.__version__)"` prints `4.2.0`; the `"node_modules/plotly.js"` entry in `Lib\site-packages\nicegui\elements\plotly\package-lock.json` shows `4.x`.
- [ ] **Step 3: Run the trial on it.** `<LOCKVENV>\Scripts\python.exe tools\plotly_heatmap_trial.py`, open `http://127.0.0.1:9641`, read the browser console (no errors), and time repaints at minute 240 and 390 for Highcharts, Plotly `best` and Plotly `fast`, nine repaints each, median, with the method in the design's "Why" section.
- [ ] **Step 4: Measure first-visit weight.** With a cold cache, record compressed bytes transferred for the trial page with only the Highcharts chart mounted and with only the Plotly chart mounted (browser network panel, or `read_network_requests`).
- [ ] **Step 5: Record and decide.** Write the numbers into "Release 0 findings". PASS needs all three: no console error and the same picture as on plotly.js 3.1.1; Plotly `fast` faster than Highcharts at both sizes; Plotly's first visit at most 1 MB compressed heavier. On any FAIL, stop here and report to the owner.
- [ ] **Step 6: Commit** the findings: `docs(plotly): release 0 findings on NiceGUI 4.2`.

### Task 2: The kit

**Files:**
- Create: `webgui/pages/plot_kit.py`
- Test: `webgui/tests/test_plot_kit.py`

**Interfaces (produces):**

```python
CONFIG: dict            # {"displayModeBar": False, "showSendToCloud": False}; never mutated
CLEAR = "rgba(0,0,0,0)"
SOLID, DASH, SHORT_DASH, DOT = "solid", "dash", "4px,3px", "dot"

def chart(figure: dict | None = None, *, height: int = 300):   # -> the element, classes "w-full"
def set_figure(element, figure: dict) -> None
def empty(height: int) -> dict                                  # a blank dark figure
def layout(height: int, *, title: str | None = None, margin: dict | None = None,
           legend: bool = False) -> dict
def level_line(value: float, color: str, *, axis: str = "y", dash: str = DASH,
               width: int = 1, text: str | None = None) -> tuple[dict, dict | None]
def split_by_sign(xs: list, ys: list) -> tuple[tuple[list, list], tuple[list, list]]
def split_by_bands(xs: list, ys: list, bounds: list[float]) -> list[tuple[list, list]]
```

- `set_figure` sends `{"data": figure["data"], "layout": figure["layout"], "config": CONFIG}`: a NEW top-level dict, so the caller's figure is untouched.
- `layout` returns transparent paper and plot, `font` in the theme's text colour with family `"inherit"`, `showlegend` as asked, `hovermode: "closest"`.
- `level_line` returns `(shape, annotation)`: a line across the whole plot on the other axis (`xref`/`yref` `"paper"`, 0 to 1), and a right-aligned label in the line's colour at 10 px when `text` is given, else `None`.
- `split_by_sign` returns `(above, below)`; each is `(xs, ys)`. A zero crossing is added to BOTH pieces at the linearly interpolated x with y `0`; separate runs within a piece are divided by one `None` in both lists; a `None` y ends a run.
- `split_by_bands` is the same idea for ascending `bounds`: `len(bounds) + 1` pieces, lowest band first, a crossing point added to both neighbours at the bound's value.

- [ ] **Step 1: Write the failing tests**

```python
def test_split_by_sign_adds_the_crossing_to_both_pieces():
    above, below = plot_kit.split_by_sign([0, 1, 2], [1, -1, 1])
    assert above == ([0, 0.5, None, 1.5, 2], [1, 0, None, 0, 1])
    assert below == ([0.5, 1, 1.5], [0, -1, 0])

def test_split_by_sign_ends_a_run_at_a_gap():
    above, below = plot_kit.split_by_sign([0, 1, 2], [1, None, 2])
    assert above == ([0, None, 2], [1, None, 2]) and below == ([], [])

def test_split_by_bands_cuts_at_each_bound():
    low, mid, high = plot_kit.split_by_bands([0, 1], [2, 8], [4.0, 6.0])
    assert low == ([0, 1 / 3], [2, 4.0])
    assert mid == ([1 / 3, 2 / 3], [4.0, 6.0])
    assert high == ([2 / 3, 1], [6.0, 8])

def test_level_line_spans_the_plot_and_labels_at_the_right():
    shape, note = plot_kit.level_line(6900.0, "#abc", text="Gamma flip 6,900.00")
    assert (shape["xref"], shape["x0"], shape["x1"]) == ("paper", 0, 1)
    assert shape["y0"] == shape["y1"] == 6900.0 and shape["line"]["dash"] == "dash"
    assert note["text"] == "Gamma flip 6,900.00" and note["xanchor"] == "right"
    assert plot_kit.level_line(1.0, "#abc")[1] is None

def test_set_figure_does_not_write_into_the_figure_it_is_handed():
    fig = {"data": [], "layout": {"height": 10}}
    sent = {}
    class El:                                   # stands in for the element
        def update_figure(self, f): sent.update(f)
    plot_kit.set_figure(El(), fig)
    assert fig == {"data": [], "layout": {"height": 10}}
    assert sent["config"] is plot_kit.CONFIG and sent["data"] is fig["data"]

def test_only_the_kit_creates_the_plotly_element():
    # every non-test .py under webgui/ except pages/plot_kit.py:
    # no "ui.plotly(" and no "elements.plotly" in its source
```

- [ ] **Step 2: Run them; expect** `ModuleNotFoundError: pages.plot_kit`.
- [ ] **Step 3: Implement `plot_kit.py`** to the interface above. Wrap `tools/plotly_heatmap_trial.py`'s element creation in `plot_kit.chart` / `set_figure` so the guard passes for `tools/` too if the guard is widened later.
- [ ] **Step 4: Run** `tests\test_plot_kit.py tests\test_ui_kit_guard.py tests\test_no_inline_style.py`; all pass.
- [ ] **Step 5: Commit** `feat(plot-kit): one module for Plotly charts`.

---

## Release 1: Dealer Positioning

### Task 3: The blend setting

**Files:**
- Modify: `shared/gamma_heat_config.py` (add `DEFAULTS["plot"] = {"blend": "fast"}`, `BLENDS = ("fast", "best")`, `def blend() -> str`, modelled on `well_height`)
- Modify: `config/gamma_heat.toml` (a `[plot]` table with `blend = "fast"` and a comment saying what each value looks like, from the design)
- Modify: `webgui/config_schema.py` (a "Heatmap picture" section in `_GAMMA_HEAT` with one choice field `plot.blend`)
- Test: `shared/tests/test_gamma_heat_config.py`, `webgui/tests/test_config_schema.py` (existing; it fails until the key is catalogued)

- [ ] **Step 1: Failing test** in `shared/tests/test_gamma_heat_config.py`: `blend()` is `"fast"` with no file; `"best"` when the loaded table says so; `"fast"` for `"sharp"` or `7`. Follow that file's existing way of feeding a table to the loader.
- [ ] **Step 2: Run; expect** `AttributeError: blend`.
- [ ] **Step 3: Implement** the three edits.
- [ ] **Step 4: Run** both test files; pass.
- [ ] **Step 5: Commit** `feat(gamma-heat): a config key for the heatmap's blend`.

### Task 4: Strike bars, and the owner's look check (gate)

**Files:**
- Create: `webgui/pages/options/gamma_plot.py`
- Test: `webgui/tests/test_gamma_plot.py`
- Modify: `tools/plotly_heatmap_trial.py` (add the strike bars, old and new, to the page)

**Interfaces (produces):**

```python
PLOT_MARGIN_TOP, PLOT_MARGIN_BOTTOM = 48, 64      # shared by bars and heatmap

def bar_figure(data, spot, view="GEX", walls=None, flip=None, n_side=None, height=680,
               yrange=None, mode="net", balanced=(), scale="adaptive", lock=None,
               frame="strike", half=None, show="level", change_window_min=30,
               basis=None, contours=None, smooth=None) -> dict
```

Same keywords and meaning as `gamma.bar_figure` today (read its docstring). Figure contract, which the tests and Task 7 rely on:

- Traces are horizontal bars (`type: "bar"`, `orientation: "h"`), `y` the strike (or distance from spot in the spot frame), `x` the exposure. Names as today: `"Call gamma"`, `"Put gamma"`, `"Projected close"`. A trace with no points is left out.
- `layout.yaxis.range` is `yrange` when given; `layout.yaxis.fixedrange` is `True`; margins top and bottom are the two constants; `barmode: "overlay"`.
- Spot, flip, walls and balanced strikes are `plot_kit.level_line` shapes on the strike axis, with today's label text.
- A locked scale sets `layout.xaxis.range` to the lock's extent, widened to any larger bar.
- Bars are flat palette colours (`_g.BAR_POS_COLOR`, `_g.BAR_NEG_COLOR`). The bevel and glow are CSS (`bevel_css`, `bevel_defs`): the owner chose bevelled bars.

- [ ] **Step 1: Port the tests.** For every test in `tests/test_options_gamma.py` that asserts on `bar_figure`'s result, write the same fact against the contract above in `tests/test_gamma_plot.py` (a bar's value and strike, the level lines and their labels, the strike range, the locked extent, the Size mode's two bars a strike, the spot frame's offsets). Do not weaken a fact to make it pass; a fact that has no Plotly equivalent is listed in the commit message.
- [ ] **Step 2: Run; expect** failures on the missing module.
- [ ] **Step 3: Implement `bar_figure`.**
- [ ] **Step 4: Run** `tests\test_gamma_plot.py`; pass.
- [ ] **Step 5: The glow.** Add one `ui.add_css` rule beside the page's other chart CSS giving `.js-plotly-plot .barlayer path` a `drop-shadow` in its own colour, and show it on the trial page.
- [ ] **Step 6: Trial page.** Show today's Highcharts bars and the new Plotly bars side by side on `tools/plotly_heatmap_trial.py`, same data, same height.
- [ ] **Step 7: Commit** `feat(gamma-plot): strike bars in Plotly`.
- [ ] **Step 8: STOP for the owner.** Send a screenshot of the two bar panels and the page's address, and ask whether the flat bars are accepted. If not: try a gradient written into the bars' SVG on `plotly_afterplot` and show that. If that is refused too, stop; do not start Task 5.

### Task 5: The heatmap

**Files:**
- Modify: `webgui/pages/options/gamma_plot.py`
- Test: `webgui/tests/test_gamma_plot.py`

**Interfaces (produces):**

```python
def heatmap_figure(rows, view="GEX", height=680, yrange=None, forward=None,
                   walls=None, spot=None, flip=None, levels=None,
                   show_tracks=False, spot_style="line", spot_interval=5,
                   projected_flip=None, mode="net", balanced=(), legend=None,
                   scale="adaptive", lock=None, frame="strike", half=None,
                   show="level", change_window_min=30, contours=None,
                   smooth=None, blend=None) -> dict
```

Same keywords and meaning as `gamma.heatmap_figure` today, plus `blend` (`None` reads `gamma_heat_config.blend()`). Read today's docstring: the ORDER of the transforms (rows plus projected rows, value, change, visible strikes, uniform grid, spot frame, smoothing, share, scale) is kept exactly, using the same `_g.` and `gamma_heat` functions. Only what is built from the finished grid changes. Figure contract:

- `data[0]` is the heatmap: `type "heatmap"`, `name "net"`, `x` the column numbers `0 … n-1`, `y` the (uniform) strikes ascending, `z` as rows of strikes (`None` for a gap), `zmin`/`zmax` `-zmax`/`+zmax` when there is one, `colorscale` the palette stops with their transparency, `showscale False`, `zsmooth` `"fast"` or `"best"` from `blend`. An empty grid gives `x == y == z == []` and no `zsmooth`.
- Other traces by `name`, each left out when it has no points: `"Spot halo"` then `"Spot"` (line style), `"Spot candles"` (`type "candlestick"`, or `"ohlc"` for the OHLC style, from `_g.ohlc_bars`), `"EM up"`, `"EM down"`, `"Flip track"`, `"Call wall track"`, `"Put wall track"` (line shape `"hv"`), `"Contours above zero"`, `"Contours below zero"`, and the same two names with `" (projected)"` for the part past "now", dashed. Gaps are `None` with `connectgaps False`.
- `layout.xaxis.range == [-0.5, n - 0.5]`; tick text is the `HH:MM` list; `layout.meta == {"times": [...], "observed": n_obs}`. `layout.yaxis.range` is `yrange`, labels hidden, `fixedrange True`; margins as the bars'.
- Level lines and the "now" divider are `plot_kit.level_line` shapes; the wash is one `layout.images` entry stretched over the plot, built from `_g._wash_background()`; the frame is a `rect` shape in `_g.PANEL_BORDER`.
- `legend` (the caller's dict) is filled exactly as today.
- The heatmap's hover text is `"<HH:MM> · Strike 6,900.00 · net 1,234"` in today's wording per mode, scale and frame (`customdata` carries the time).

- [ ] **Step 1: Port the tests** for `heatmap_figure` from `tests/test_options_gamma.py`, `tests/test_gamma_forward.py` and `tests/test_gamma_shared_fig.py` to the contract, plus these three (Review Focus 1 to 3):

```python
def test_a_session_with_no_usable_cell_draws_an_empty_grid():
    rows = [(1766500200 + 60 * i, 6900.0, None, None, None, 0.0, {6900.0: {"call": 0, "put": 0, "net": 0}})
            for i in range(5)]
    heat = gamma_plot.heatmap_figure(rows)["data"][0]
    assert heat["z"] == [] and "zsmooth" not in heat

def test_an_uneven_ladder_is_sent_as_an_even_grid():
    # strikes 100, 105, 110, 120, 130 with a non-zero net in every cell
    ys = gamma_plot.heatmap_figure(rows, yrange=(100, 130))["data"][0]["y"]
    assert len({round(b - a, 6) for a, b in zip(ys, ys[1:])}) == 1

def test_a_gap_in_a_level_track_keeps_later_points_in_their_column():
    fig = gamma_plot.heatmap_figure(rows, levels={"flip": [6890.0, None, 6895.0]}, show_tracks=True)
    track = next(t for t in fig["data"] if t["name"] == "Flip track")
    assert track["x"] == [0, 1, 2] and track["y"] == [6890.0, None, 6895.0]
```

- [ ] **Step 2: Run; expect** `AttributeError: heatmap_figure`.
- [ ] **Step 3: Implement.** `tools/plotly_heatmap_trial.py`'s `plotly_figure` shows the Plotly side of every element; build it from the grid directly, with no Highcharts dict in between.
- [ ] **Step 4: Run** `tests\test_gamma_plot.py`; pass.
- [ ] **Step 5: Commit** `feat(gamma-plot): the heatmap in Plotly`.

### Task 6: Hedge strip, gravity well, ridge plot

**Files:**
- Modify: `webgui/pages/options/gamma_plot.py`
- Test: `webgui/tests/test_gamma_plot.py`

**Interfaces (produces):**

```python
def hedge_figure(hedge_rows, times, height=150, col_ts=None) -> dict
def well_figure(points, spot, flip=None, height=None) -> dict      # None -> _g.WELL_HEIGHT
def ridge_figure(ridges, view="GEX", mode="net", height=None, window=None) -> dict
```

Same keywords and meaning as the three `gamma.` builders today. Contract:

- **Hedge:** two `bar` traces, `"Dealers buy"` and `"Dealers sell"`, from `_g.hedge_points` (x the heatmap column, y billions), in `_g.HEDGE_BUY_COLOR` / `_g.HEDGE_SELL_COLOR`; `layout.xaxis.range == [-0.5, len(times) - 0.5]` so it sits under the heatmap's columns; a zero line.
- **Well:** the ground as two filled traces from `plot_kit.split_by_sign` (`"Valley"` with `_g.WELL_VALLEY_FILL`, `"Hill"` with `_g.WELL_HILL_FILL`, `fill "tozeroy"`), a `"Price"` marker trace with its text tag, a `"Low point"` diamond marker, the flip as a level line.
- **Ridge:** per ridge and per sign run, an upper and a lower trace with `fill "tonexty"` in `_g.RIDGE_ABOVE_FILL` / `_g.RIDGE_BELOW_FILL`, named by the ridge's time, drawn back to front; one `"Price"` marker trace; each ridge's baseline as a level line.

- [ ] **Step 1: Port the tests** from `tests/test_options_gamma.py` (hedge), `tests/test_gamma_well.py` and `tests/test_gamma_ridge.py` to the contract.
- [ ] **Step 2: Run; expect** the three `AttributeError`s.
- [ ] **Step 3: Implement** the three builders.
- [ ] **Step 4: Run** `tests\test_gamma_plot.py`; pass.
- [ ] **Step 5: Commit** `feat(gamma-plot): hedge strip, gravity well and ridge plot in Plotly`.

### Task 7: Wire the page and delete the Highcharts side

**Files:**
- Modify: `webgui/pages/options/gamma.py`
- Modify: `webgui/tests/test_options_gamma.py`, `test_gamma_well.py`, `test_gamma_ridge.py`, `test_gamma_forward.py`, `test_gamma_shared_fig.py`, `test_gamma_public_page.py`, `test_gamma_timing.py`, `test_render_size.py`

**Interfaces (consumes):** `plot_kit.chart`, `plot_kit.set_figure`, `plot_kit.empty`; the five `gamma_plot` builders; `gamma_plot.PLOT_MARGIN_TOP` / `PLOT_MARGIN_BOTTOM`.

- [ ] **Step 1: Baseline.** Before editing, open Dealer Positioning on the harness with a seeded session and record the page clock's `bar` and `heat` times (`gamma_timing`) and a browser repaint time, as in Task 1.
- [ ] **Step 2: Swap the elements.** The five `ui.highchart(...)` sites become `plot_kit.chart(...)`; every `_set_figure(...)` and `_set_chart(...)` becomes `plot_kit.set_figure(...)` with the `gamma_plot` builder. `_gfig.figure` is called with `gamma_plot.heatmap_figure` and no `renew`.
- [ ] **Step 3: Delete** from `gamma.py`: `bar_figure`, `heatmap_figure`, `hedge_figure`, `well_figure`, `ridge_figure`, `_heat_init_fig`, `_empty_fig`, `_set_figure`, `_set_chart`, `chart_kind` and `state["chart_kind"]`, `renew_contour_builds` and `_CONTOUR_BUILD`, `candle_points`, `_coloraxis`, `_base_chart`, `_dark_axis`, `_apply_wash`, `_HEAT_PRESS_TOOLTIP_JS`, `_reflow_charts` and its calls, and any helper only they used (`_wash_background`, `ohlc_bars`, `hedge_points`, `heatmap_matrix`, `uniform_strike_grid`, `track_points` and the palette constants STAY: `gamma_plot` uses them). `gamma_shared_fig.figure`'s `renew` parameter is removed with its test.
- [ ] **Step 4: Crosshair.** `_CROSSHAIR_JS` finds each panel's plot band from `.js-plotly-plot` and the two margin constants. It still draws one horizontal line across the bars and the heatmap and a vertical line in the hovered panel.
- [ ] **Step 5: Press-and-hold tooltip.** Hover text on the heatmap and the spot line shows only while the left button is held, and hides on release anywhere. Mechanism is yours; one way is a script that toggles `layout.hovermode` between `false` and `"closest"` through `Plotly.relayout` on mousedown and mouseup.
- [ ] **Step 6: Tests.** Delete the tests of the deleted builders (their facts moved in Tasks 4 to 6); update the page-level tests to the new element and builder names. `test_render_size.py`'s figure for `gamma.render` is lowered to the new size.
- [ ] **Step 7: Run** the whole webgui suite with the lock venv; the failing set equals `main`'s (expected: empty).
- [ ] **Step 8: Browser check on the harness**, app frame and `--public`, desktop width and the phone preset. Each of these must hold:
  - all four views draw bars and heatmap; a view change leaves nothing of the previous view (Review Focus 5);
  - the hedge strip appears at full width for a symbol with a 0-DTE book and is absent otherwise; the well shows on Gamma, the ridge on all four;
  - Value, Show, Scale, Frame, smoothing, contours, level tracks and the three spot styles each change the picture as they do on `main`;
  - bars and heatmap strike axes line up to the pixel (same level line at the same height in both panels); the crosshair spans both; press-and-hold shows the tooltip and plain hover does not;
  - Net Premium & Flow (app and `--public`): the SVG panels are unchanged and no empty chart box shows;
  - the console has no error; the after-timings are below Step 1's.
- [ ] **Step 9: Commit** `feat(gamma): Dealer Positioning draws with Plotly`, with the before and after timings in the message.

### Task 8: Documents, and hand back

**Files:**
- Modify: `docs/CHANGELOG.md` (dated entry: what moved, the timings, the bars' look, the blend key)
- Modify: `docs/webgui-routes.md` (Dealer Positioning's chart section)
- Modify: `docs/manuals/` Technical Reference and User Guide where they describe the bars' look, the tooltip or the heatmap picture; rebuild with `build_docs.py`
- Modify: `webgui/page_help.py` if its Dealer Positioning text names a changed behaviour
- Modify: `CLAUDE.md`: the tech-stack row reads "Highcharts and Plotly (migrating; Dealer Positioning is on Plotly)"; the two heatmap traps that no longer apply (uniform-grid raster rule if Task 7 found it unneeded, the contour `pointStart` rule) are corrected in place; add the kit rule ("a Plotly chart is made through `pages/plot_kit.py`; its `config` is one constant").
- Modify: `docs/reference/webgui-dev-notes.md`: a short Plotly section with what Tasks 1 and 7 learned.

- [ ] **Step 1: Make the edits.** `tests/test_claude_md_size.py` (repo root) must still pass.
- [ ] **Step 2: Run** the webgui suite and `tests/` at the repo root with the lock venv.
- [ ] **Step 3: Commit** `docs(plotly): Dealer Positioning on Plotly`.
- [ ] **Step 4: Hand back to the owner** with the branch name, the timings and screenshots of the four views. Merging to `main`, pushing and `tools/promote.sh` (outside market hours) are the owner's.
