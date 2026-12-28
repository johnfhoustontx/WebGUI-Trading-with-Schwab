"""Guard: the converted Options pages/helpers are inline-style-free (Tailwind-only).

Phase 2 of the Tailwind-first migration removes every inline `.style()` from the
shared `pages/options/*` helpers; Phase 3a extends this to the six signal-table
screens (Scanner/Swing/Captured/Paper/Paper-Portfolio/Rescue), which ALSO drop the
Vue `:style=` bindings in their Quasar table slots — dynamic cell colors map to
stamped Tailwind `:class` bindings instead. These tests prevent a regression that
reintroduces either an inline `.style()` or a slot `:style=`.
"""
import pathlib

import pytest


def test_options_helpers_have_no_inline_style():
    base = pathlib.Path(__file__).resolve().parents[1] / "pages" / "options"
    for fn in ["detail.py", "overlay.py", "leg_editor.py", "strategy_menu.py",
               "entry_panel.py", "chain_grid.py", "entry.py", "handoff.py",
               "checks_table.py", "checks.py", "checks_feed.py", "book_fit.py",
               "funnel_view.py", "rate_trade.py", "persistence.py"]:
        src = (base / fn).read_text(encoding="utf-8")
        assert ".style(" not in src, f"{fn} still uses .style()"


# Phase 3a signal-table screens: no `.style(` AND no `:style=` (slot bindings).
PHASE_3A_FILES = ["scanner.py", "swing.py", "captured.py", "paper.py",
                  "portfolio.py", "rescue.py", "finder_live.py", "rescue_live.py",
                  "calc_live.py", "pub_chain_view.py", "sim_live.py",
                  "em_live.py",
                  "after_hours.py"]


def test_phase3a_pages_have_no_inline_style():
    base = pathlib.Path(__file__).resolve().parents[1] / "pages" / "options"
    for fn in PHASE_3A_FILES:
        src = (base / fn).read_text(encoding="utf-8")
        assert ".style(" not in src, f"{fn} still uses .style()"
        assert ":style=" not in src, f"{fn} still uses a Vue :style= slot binding"


# Phase 3b builder/analytic screens: Calculator + Simulator on Tailwind tokens.
# The Calculator's P/L heatmap grid is a raw ``ui.html()`` HTML string with inline
# ``style=`` attributes (NOT the `.style(` method / Vue `:style=` binding) — so it
# is out of scope and the guard (which checks `.style(`/`:style=`) still passes.
PHASE_3B_FILES = ["calculator.py", "simulator.py"]


def test_phase3b_pages_have_no_inline_style():
    base = pathlib.Path(__file__).resolve().parents[1] / "pages" / "options"
    for fn in PHASE_3B_FILES:
        src = (base / fn).read_text(encoding="utf-8")
        assert ".style(" not in src, f"{fn} still uses .style()"
        assert ":style=" not in src, f"{fn} still uses a Vue :style= slot binding"


# Phase 3c chart-heavy screens: Gamma + Expected-Move on Tailwind only.
# Gamma's dynamic colors are palette-mapped and its panel flex uses a runtime
# arbitrary Tailwind class; ``EXPLAIN_CSS`` is a ``ui.add_css`` of a CSS STRING
# (styles the Explain ``ui.html()`` fragment) — NOT a `.style(`/`:style=`, so it
# passes. The Highcharts option dicts (chart colors) are out of scope. Expected-Move
# was already inline-style-free — it only joins this guard.
# gamma_heat.py is Gamma's pure transform library (2026-10-09). Its legend is a
# raw SVG string for ``ui.html()``, out of scope the same way; the guard is what
# stops a widget arriving there with a `.style(` attached.
PHASE_3C_FILES = ["gamma.py", "gamma_heat.py", "gamma_well.py", "gamma_ridge.py",
                  "expected_move.py"]


def test_phase3c_pages_have_no_inline_style():
    base = pathlib.Path(__file__).resolve().parents[1] / "pages" / "options"
    for fn in PHASE_3C_FILES:
        src = (base / fn).read_text(encoding="utf-8")
        assert ".style(" not in src, f"{fn} still uses .style()"
        assert ":style=" not in src, f"{fn} still uses a Vue :style= slot binding"


# Standalone Tier-1 reader pages: Tailwind tokens + colored-cell slots binding
# stamped `_*_class` fields (no `.style(`, no Vue `:style=`).
# income.py is the same shape: a read-only board whose only dynamic colours are
# the earnings state and the score zone, both stamped as fixed palette classes
# and bound through a slot's ``:class``.
# shares.py is the same shape again: a read-only table whose one dynamic colour
# is the unrealized sign, stamped as a fixed palette class and bound via ``:class``.
# scalp.py (Opening Scalp, 2026-10-18) too: the row tone, the mark and the agree /
# disagree word are stamped fixed classes and bound through slots' ``:class``.
OPTIONS_MATRIX_FILES = ["matrix.py", "flow.py", "income.py", "shares.py", "scalp.py"]


def test_options_matrix_page_has_no_inline_style():
    base = pathlib.Path(__file__).resolve().parents[1] / "pages" / "options"
    for fn in OPTIONS_MATRIX_FILES:
        src = (base / fn).read_text(encoding="utf-8")
        assert ".style(" not in src, f"{fn} still uses .style()"
        assert ":style=" not in src, f"{fn} still uses a Vue :style= slot binding"


# Phase 4: the Trade page (the last DASHBOARD_CSS consumer) on Tailwind tokens +
# palette-maps. Verdict/bias dynamic colors became `text-[…]`/`bg-[…]` classes
# (reactive verdict-card sites swapped via .classes(remove=…, add=…)), so the
# page carried no `.style(` and no Vue `:style=` slot binding.
# ⚠ That page's `render` was deleted on 2026-09-20 — nothing routed it — and the
# module is now the family's pure builder library. The guard stays: it is what
# stops a widget coming back here with a `.style(` attached.
def test_trade_page_has_no_inline_style():
    base = pathlib.Path(__file__).resolve().parents[1] / "pages"
    src = (base / "trade.py").read_text(encoding="utf-8")
    assert ".style(" not in src, "trade.py still uses .style()"
    assert ":style=" not in src, "trade.py still uses a Vue :style= slot binding"


# The Signal Desk terminal redesign: four screens plus their shared shell and
# token vocabulary. The source design was authored entirely in inline styles, so
# these are exactly the files where the standard could have quietly lapsed.
@pytest.mark.parametrize("name", [
    "terminal_theme.py", "trade_terminal.py", "trade_shell.py",
    "trade_overview.py", "trade_evidence.py", "trade_plan_screen.py",
])
def test_signal_desk_screens_have_no_inline_style(name):
    base = pathlib.Path(__file__).resolve().parents[1] / "pages"
    src = (base / name).read_text(encoding="utf-8")
    assert ".style(" not in src, f"{name} still uses .style()"
    assert ":style=" not in src, f"{name} still uses a Vue :style= binding"


# The Rank Board joined in Phase 5 and keeps its own guard: it is the one Signal
# Desk screen with a Quasar table, so it has a slot-binding surface the others
# do not.
def test_trade_board_page_has_no_inline_style():
    base = pathlib.Path(__file__).resolve().parents[1] / "pages"
    src = (base / "trade_board.py").read_text(encoding="utf-8")
    assert ".style(" not in src, "trade_board.py still uses .style()"
    assert ":style=" not in src, "trade_board.py still uses a Vue :style= binding"


# Phase 5: the top-level Sentiment + Sector-Rotation pages on Tailwind only. These
# keep their OWN look (NOT the navy dashboard theme), so their dynamic colors map to
# a LOCAL 5-color Tailwind class palette (not the theme tokens); reactive in-place
# recolors swap via .classes(remove=…, add=…). The `.sent-sectors` ui.add_css block
# is gone — its borders/hover now ride Tailwind on the sector/industry rows.
def test_sentiment_pages_have_no_inline_style():
    base = pathlib.Path(__file__).resolve().parents[1] / "pages"
    for fn in ["sentiment.py", "sentiment_sectors.py", "sentiment_rotation.py",
               "sentiment_rrg.py", "sentiment_momentum.py",
               # The sector heat grid and its pure display language. The grid is
               # the strongest case in the app for the standard holding: it is
               # nothing BUT colour and measurement, and it still needs no
               # `.style()` and no `ui.add_css` block of its own.
               "sector_heat.py",
               # The Sector Rotation board and its display language. Its
               # diverging gauge is absolutely-positioned percentages — the
               # shape most likely to reach for `.style()` — and it does not:
               # runtime `left-[…%]`/`w-[…%]` arbitraries carry it, the
               # documented continuous-value exception.
               "rotation_view.py", "oklch.py",
               # The hand-drawn RRG plot. Its markers and ticks are runtime
               # percentage arbitraries; its only non-utility content is the
               # trail layer, a raw `ui.html()` SVG string — the documented
               # out-of-scope case, same as pages/rings.py.
               "rrg_view.py",
               # The Bull / Bear Map and its pure display language. The map's
               # only runtime-built class is the breadth bar's `w-[N%]` — the
               # documented continuous-value exception — and its one
               # `ui.add_css` block reaches Quasar's expansion internals, which
               # `.classes()` cannot. The pure module is clean today; it joins
               # the guard so it stays that way, as its four 2026-08-17 siblings
               # (sector_heat / rotation_view / rrg_view / momentum_view) do.
               "sentiment_bullbear.py", "bullbear.py",
               # The Momentum page's guided layout. Its diverging component
               # bars and rank chart are runtime percentage arbitraries; the
               # rank lines are a raw `ui.html()` SVG string.
               "momentum_view.py",
               # The Market Regime Console. Its whole design is glows, hairline
               # grids and gradients — the shapes most likely to reach for
               # `.style()` — and a Phase 0/2 spike measured that every one of
               # them generates as a Tailwind arbitrary, so there is no excuse.
               "console.py", "console_cards.py", "console_regime.py",
               "console_page.py", "console_dial.py", "regime_mix.py",
               "rings.py"]:
        src = (base / fn).read_text(encoding="utf-8")
        assert ".style(" not in src, f"{fn} still uses .style()"
        assert ":style=" not in src, f"{fn} still uses a Vue :style= slot binding"


# Phase 8: status.py widths → Tailwind `min-w-[Npx]`; the remaining utility pages
# (settings/terminate/manuals) carry no inline `.style()`. eod.py joins the guard
# too: its `EOD_CSS` styles an out-of-scope `ui.html()` report fragment via
# `ui.add_css` and its HTML uses bare `style=` attributes (NOT the `.style(`
# method / Vue `:style=` binding), so the guard — which checks `.style(`/`:style=`
# — correctly passes. (status.py keeps its Quasar `ui.icon().props(color=…)` props,
# out of scope.)
# The Desk joins them: its structure bar and hotness bar are absolutely-
# positioned runtime percentage arbitraries (the documented continuous-value
# exception), and its rings are a raw ``ui.html()`` SVG string built by
# ``pages/rings.py`` — the out-of-scope case, not an inline style.
PHASE_8_FILES = ["status.py", "settings.py", "terminate.py", "manuals.py",
                 "eod.py", "idea_review.py", "market.py", "ticker.py", "desk.py",
                 # The Desk's structure-bar geometry, shared with the Symbol
                 # Dossier — pure today; it joins the guard beside desk.py.
                 "structure.py",
                 # The Symbol Snapshot: the pure fact-builders, the page, the
                 # tiles and the board's figures. (The board's own document,
                 # snapshot_doc.py, is a raw HTML page: out of scope.)
                 "symbol_facts.py", "symbol.py", "snapshot_tiles.py",
                 "snapshot_facts.py",
                 # Settings -> Configuration.
                 "config_editor.py",
                 # Post to X, and the Social Cards page that absorbed it.
                 "x_post.py", "social_cards.py",
                 # Send a trade idea to ThinkorSwim (live orders, Phase 1).
                 "send_order.py", "idea_banner.py",
                 # ... and today's live orders (Phase 3).
                 "live_orders.py",
                 # The site Blog's page: upload, preview, publish.
                 "blog.py",
                 # Market News - the pure facts module, and its page.
                 "news_view.py", "news.py",
                 # ... and its public screen (2026-09-26).
                 "news_live.py",
                 # X Feed - the pure view model, its page and the page's parts.
                 "xfeed_view.py", "xfeed.py", "xfeed_parts.py",
                 # Model Health (More), ML roadmap Phase 1.
                 "model_health.py"]


def test_utility_pages_have_no_inline_style():
    base = pathlib.Path(__file__).resolve().parents[1] / "pages"
    for fn in PHASE_8_FILES:
        src = (base / fn).read_text(encoding="utf-8")
        assert ".style(" not in src, f"{fn} still uses .style()"
        assert ":style=" not in src, f"{fn} still uses a Vue :style= slot binding"


# Phase 5's own screens. ⚠ ``PHASE_3A_FILES``' "portfolio.py" is
# ``pages/options/portfolio.py`` — the Paper Account board — so the TOP-LEVEL
# Portfolio page has never been covered here, and neither had the scorecard
# vocabulary the Paper Account page uses. Both are clean today; they join the
# guard so they stay that way now that their tables, buttons and dialogs come
# from the kit. (Claude Trades was on this list until it was removed, 2026-09-22.)
PHASE_5_FILES = ["portfolio.py", "scorecard.py"]


def test_phase5_pages_have_no_inline_style():
    base = pathlib.Path(__file__).resolve().parents[1] / "pages"
    for fn in PHASE_5_FILES:
        src = (base / fn).read_text(encoding="utf-8")
        assert ".style(" not in src, f"{fn} still uses .style()"
        assert ":style=" not in src, f"{fn} still uses a Vue :style= slot binding"


# The page kit and the Appearance tab (2026-09-19 consistency work): the kit is
# what every page's controls are built from, so a .style() there would spread
# to every screen at once.
def test_ui_kit_and_appearance_have_no_inline_style():
    base = pathlib.Path(__file__).resolve().parents[1] / "pages"
    for fn in ("ui_kit.py", "appearance.py"):
        path = base / fn
        if not path.exists():          # appearance.py lands in Task 16
            continue
        src = path.read_text(encoding="utf-8")
        assert ".style(" not in src, f"{fn} still uses .style()"
        assert ":style=" not in src, f"{fn} still uses a Vue :style= slot binding"
