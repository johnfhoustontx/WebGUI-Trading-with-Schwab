# /sentiment dial tiles Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Put the Desk's Sentiment / Trend / Momentum gauges and its five regime
slabs on `/sentiment`, with the Regime Share block collapsed under the slabs.

**Architecture:** Tier 1 only. The console cards (`console_cards`) draw the
Desk's gauges (`desk_gauges` facts, `gauge3d` SVG) in place of the hero numbers
and meters; `console_page.render()` mounts the regime tile and its expander ONCE
and `apply()` paints them in place, rebuilding only the cards and the expander's
inside.

**Tech Stack:** NiceGUI, Tailwind classes, pytest.

**Spec:** `docs/plans/2026-12-10-sentiment-dial-tiles-design.md`

## Global Constraints

- Tailwind classes only; no `.style()`, no inline `style=`; text sizes 10-14,
  16, or 17+ (`theme.TEXT_STEPS`, `TITLE_PX`, `DISPLAY_MIN_PX`).
- No new raw `ui.tooltip` / `ui.expansion` (`test_kit_ratchet.py`): reuse
  `console_cards.pill_tooltip` and `kit.expansion`.
- `console_*` modules never import `pages.desk` or `pages.sentiment`.
- One derivation of the regime display dict: it moves from `desk.py` to
  `regime_strip.display`; `desk.regime_display` stays as a re-export.
- `console_dial` stays (gauge.py, rings.py and `options_svc` use it).

## Review Focus

1. A repaint (2 s poll, version bump) must not replay the slab sweep or close an
   open expander — test: open, repaint, still open and `handle["painted"]` kept.
2. Cold cache: gauges draw no needle and hover "No reading yet.", slabs dim,
   expander shows "Waiting for regime…".
3. A regime view published before the composite still lights its slab (the old
   cold branch passed `{}`).
4. A Trending regime going down recolours in place (already `regime_strip.paint`).
5. Off-hours close notes still reach the Sentiment / Trend heads and the regime
   tile (`AS OF …`).

---

### Task 1: one regime display derivation

**Files:** Modify `webgui/pages/regime_strip.py`, `webgui/pages/desk.py:833-866`.
Test: `webgui/tests/test_regime_strip.py`.

- [ ] Test `test_display_is_the_desks_regime_display`: `RS.display is desk.regime_display`,
  and `RS.display({"label": "Softening", "committed_label": "trending"})["line"]`
  equals today's `desk.regime_display` output for the same view.
- [ ] Move the body of `desk.regime_display(regime_view) -> dict` into
  `regime_strip.display`; desk imports it as `regime_display` with a `# noqa: F401`
  naming its readers (symbol.py, symbol_facts, tests).
- [ ] Run `test_regime_strip.py test_desk.py test_desk_strip_parity.py`.

### Task 2: the three cards draw the Desk's gauges

**Files:** Modify `webgui/pages/console_cards.py`. Tests:
`webgui/tests/test_console_cards.py`, `webgui/tests/test_sentiment.py`.

**Interfaces (produced):**
- `render_sentiment_card(arcs, bias, total, confidence, picture="", close="", size="")`
- `render_trend_card(arcs, short_state, verdict, guidance, picture="", close="")` (unchanged)
- `render_signals_card(rows, velocity_values, divergence_detail, close="", derived=None, momentum_picture="")`
- `GAUGE_UID = "sg"`; gauges carry ids `sg-sentiment`, `sg-trend`, `sg-momentum`.
- `horizons_text(arcs) -> str`: `"Day 72 · Week 30 · Month 30"`, `—` for a None.

- [ ] Tests: each gauge id present exactly once; the horizons line reads each
  card's own payload (`Day 72 · Week 30 · Month 30`, `Day 64 · Week 58 · Month 41`
  for `_seed_cache`); `POSITION SIZE` + `0.85x` labels when derived size is
  `0.85x`, none when absent; Signals has no `BIAS` label and its momentum pill
  `RISING` carries `band_word_picture("momentum", "Rising")`; an empty cache's
  gauges hover "No reading yet.".
- [ ] Replace `_hero` / `_meters` with the gauge (`desk_gauges.sentiment_gauge` /
  `trend_gauge` / `momentum_gauge`, `desk_gauges.svg(facts, GAUGE_UID)`, hover via
  `pill_tooltip`) and a pill + `horizons_text` line. Sentiment footer gains a
  POSITION SIZE row when `size` is a value. Signals: Momentum gauge, its pill and
  descriptor, then the non-bias, non-momentum rows, the ROC bars, the divergence
  box. Delete `HERO_VALUE`, `KICKER`, `delta_parts` and their tests.
- [ ] `sentiment._apply` passes `size` (tiles' `modifier`), `momentum_derived`,
  `momentum_picture`.

### Task 3: regime tile + collapsed Regime Share, mounted once

**Files:** Modify `webgui/pages/console_regime.py`, `webgui/pages/console_page.py`,
`webgui/pages/sentiment.py` (`_apply` cold branch). Test: `webgui/tests/test_sentiment.py`.

**Interfaces (produced):**
- `console_regime.mount_regime_tile() -> dict` (`strip`, `meta`, `expansion`, `body`)
- `console_regime.paint_regime_tile(handle, regime, points, close="")`
- `console_regime.render_lead_card(points)` (the LEAD / TIGHTEST pair)
- `console_page.render() -> SimpleNamespace(cards, regime, footer)`; `apply(handle, ctx)`.

- [ ] Tests: the regime tile's hover equals
  `RS.regime_strip(RS.display(view))["tip"]`; the expander starts closed and
  holds "REGIME SHARE"; opened, then a version-bump repaint, it is still open and
  the strip handle is the same object; the cold branch lights a published regime;
  clicking the tile toggles the expander; no `regime-dial-` svg remains.
- [ ] Build: outer card (app ground/border, 12px) → `regime_strip.mount` (title
  `REGIME`, click toggles the expander) → close-note label top right →
  `kit.expansion("Regime share, lead and diagnostic tags", icon="leaderboard")`
  whose body is rebuilt with lead card + tags (left) and share table + callouts
  (right). Delete `render_dial_card`, `regime_mark` (if unused) and the
  `console_dial` import.

### Task 4: docs and the full suite

**Files:** `webgui/page_help.py` (`/sentiment`), `docs/manuals/user-guide/user-guide.md`,
`docs/manuals/reference-guide/reference-guide.md`,
`docs/manuals/technical-reference/technical-reference.md` (and their built
copies if `build_docs.py` runs here), `docs/webgui-routes.md`, `docs/CHANGELOG.md`.

- [ ] Rewrite the passages that describe the rings / hero / Bias tile / regime
  dial for the gauges, the Momentum dial, position size under Sentiment, and the
  collapsed Regime Share.
- [ ] `cd webgui && pytest` — compare the failing SET with `main`'s.
- [ ] Harness check (`tools/ui_harness.py sentiment --frame /sentiment`, synthetic
  seed): page draws, sweep settles, expander toggles and survives a repaint.
- [ ] Delete `webgui/pages/zz_preview_sentiment.py`; commit on the branch.
