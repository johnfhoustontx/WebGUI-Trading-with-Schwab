"""The pure band builders in ``pages/symbol.py``.

They were the Symbol Dossier's; since 2026-12-27 the Symbol Snapshot's board
(``pages/snapshot_facts.py``) is built from them, so what they say about a
wall, a regime, a signal or an alert is still pinned here. The page itself is
pinned in ``tests/test_snapshot_tiles.py``.
"""
import ast
import inspect
import pathlib
import time

import pytest

from pages import copy as _copy
from pages import symbol as sp
from pages import symbol_facts as sf

_SRC = pathlib.Path(sp.__file__).read_text(encoding="utf-8")
TODAY = "2026-09-18"


# ── the earnings line ──────────────────────────────────────────────────────

def test_not_listed_reads_not_covered_never_none_scheduled():
    # Conflating these is what makes an earnings gate fail open.
    line = sp.earnings_line(None, "not_listed", TODAY)
    assert "not covered" in line
    assert "none scheduled" not in line.lower()


def test_none_scheduled_has_its_own_wording():
    line = sp.earnings_line(None, "none_scheduled", TODAY)
    assert "none scheduled" in line.lower()
    assert "not covered" not in line


def test_an_upcoming_report_shows_its_date_and_distance():
    assert sp.earnings_line("2026-10-23", "upcoming", TODAY) == \
        "Earnings Oct 23 · in 35 days"


def test_a_cached_date_without_a_status_still_shows_the_date():
    # The scan funnel carries the date its gate read but never the status.
    assert sp.earnings_line("2026-09-19", None, TODAY) == \
        "Earnings Sep 19 · tomorrow"


def test_a_report_today_says_today():
    assert sp.earnings_line("2026-09-18", "upcoming", TODAY) == \
        "Earnings Sep 18 · today"


def test_no_date_and_no_status_claims_nothing():
    line = sp.earnings_line(None, None, TODAY)
    assert "none scheduled" not in line.lower()
    assert "not covered" not in line


# ── the structure and volatility bands ─────────────────────────────────────

def _facts(**kw):
    f = dict.fromkeys(sf.FACT_KEYS)
    f.update(kw)
    return f


def test_structure_reads_the_flip_side_and_the_bar():
    s = sp.structure_band(_facts(spot=105.0, flip=100.0, put_wall=90.0,
                                 call_wall=110.0, net_gex=2.4e9,
                                 gex_regime="above",
                                 dealer_regime="charm_grind"))
    assert s["side"] == "above"
    assert s["pos"] == {"put_wall": 0.0, "call_wall": 100.0,
                        "spot": 75.0, "flip": 50.0}
    assert s["regime_word"] == "LONG GAMMA · PINS"
    assert s["setup"] == "GRIND"
    assert s["net_gex_text"] == "+2.40B"


def test_an_all_zero_gex_grid_withholds_the_walls():
    # Index open interest reads 0 after hours; walls picked from a zero grid are
    # arbitrary, the Desk's own rule.
    s = sp.structure_band(_facts(spot=105.0, flip=100.0, put_wall=90.0,
                                 call_wall=110.0, net_gex=0.0))
    assert s["pos"] is None and s["walls_withheld"] is True


def test_a_fetched_symbol_gets_its_regime_word_from_its_own_flip():
    s = sp.structure_band(_facts(spot=95.0, flip=100.0))
    assert s["regime_word"] == "SHORT GAMMA · RUNS"


def test_volatility_band_words_are_the_scorers():
    v = sp.volatility_band(_facts(spot=100.0, iv_rank=62.0, current_iv=36.0,
                                  hv_current=30.0, atm_iv=36.5,
                                  iv_state="rising"))
    assert v["band"] == "high"
    assert v["iv_hv_text"] == "IV 36.00 vs HV 30.00 · high (1.20×)"
    assert v["em_day"] == pytest.approx(100 * 0.365 / 365 ** 0.5)


def test_volatility_without_an_hv_reading_names_no_band():
    v = sp.volatility_band(_facts(current_iv=36.0))
    assert v["band"] == "na"
    assert v["iv_hv_text"] == "IV vs HV —"


def test_expected_move_falls_back_to_the_fetched_iv():
    # An off-watchlist dossier has no matrix ATM IV; its current_iv is the same
    # percent basis (both are the scan's own definitions).
    v = sp.volatility_band(_facts(spot=100.0, current_iv=36.5))
    assert v["em_day"] == pytest.approx(100 * 0.365 / 365 ** 0.5)


# ── the three absences render differently ──────────────────────────────────

def test_signals_cold_feed_quiet_tape_and_stale_day_are_distinct():
    cold = sp.signal_band("MU", None, TODAY)
    quiet = sp.signal_band("MU", {"date": TODAY, "signals_0dte": []}, TODAY)
    stale = sp.signal_band("MU", {"date": "2026-09-17"}, TODAY)
    assert cold["message"] == _copy.WAITING_OPTIONS
    assert quiet["message"] == "No signals for MU today."
    assert stale["message"] and stale["message"] not in (
        cold["message"], quiet["message"])


def test_flow_cold_and_quiet_are_distinct():
    assert sp.flow_band("MU", None)["message"] == _copy.WAITING_OPTIONS
    assert sp.flow_band("MU", {"alerts": []})["message"] == \
        "No flow alerts for MU today."


# ── the signal band's persistence marks (Task D8) ──────────────────────────

def _setups_entry():
    """A setups entry shaped exactly as ``options_svc.compute.merge_setups``
    writes it: stamped at the 09:15 scan, seen at three scans with one missed
    between them (last_seq jumped), best score each time."""
    return {"first_seen": "2026-09-18T09:15:00-05:00", "seen": 3,
            "scores": [61.0, 64.0, 66.5], "gaps": 1, "last_seq": 5}


def _day_env():
    return {"date": TODAY,
            "signals_0dte": [],
            "signals_swing": [
                {"id": "s1", "symbol": "MU", "type": "PCS",
                 "expiration": "2026-10-02", "dte": 14,
                 "short_strike": 170.0, "long_strike": 165.0,
                 "credit": 1.2, "composite_score": 66.5, "live": True,
                 "setup_key": "MU|PCS|2026-10-02|put"},
                {"id": "s2", "symbol": "NVDA", "type": "PCS",
                 "composite_score": 80.0, "live": True,
                 "setup_key": "NVDA|PCS|2026-10-02|put"}],
            "signals_directional": [],
            "setups": {"MU|PCS|2026-10-02|put": _setups_entry()}}


def test_the_band_reports_a_setup_that_outlived_its_rows():
    # The sentence the coarse key exists to produce.
    band = sp.signal_band("MU", _day_env(), TODAY)
    assert [d["detail"] for d in band["setups"]] == [
        "Live since 09:15 · 1 gap"]


def test_signal_rows_are_this_symbols_with_age_and_trend():
    band = sp.signal_band("MU", _day_env(), TODAY)
    assert [r["id"] for r in band["rows"]] == ["s1"]
    row = band["rows"][0]
    assert row["seen_since"] == "09:15 · 3x"
    assert row["score_trend"] == "new"          # three readings < the window
    assert row["spark"].startswith("<svg")
    assert row["stale"] is False


def test_a_row_with_no_setup_entry_dashes_rather_than_claims_new():
    env = _day_env()
    env["setups"] = {}
    row = sp.signal_band("MU", env, TODAY)["rows"][0]
    assert row["seen_since"] == "—"
    assert row["spark"] == ""
    assert sp.signal_band("MU", env, TODAY)["setups"] == []


def test_a_dropped_signal_is_marked_stale_but_keeps_its_age():
    env = _day_env()
    env["signals_swing"][0]["live"] = False
    env["signals_swing"][0]["stale_since"] = "2026-09-18T11:00:00"
    row = sp.signal_band("MU", env, TODAY)["rows"][0]
    assert row["stale"] is True
    assert row["seen_since"] == "09:15 · 3x"


def _structure(row_id="x1", structure="LONG_STRADDLE", label="Long Straddle"):
    return {"id": row_id, "symbol": "MU", "type": structure, "group": "STRADDLE",
            "family": "VOLATILITY", "strategy_label": label, "bias": "neutral",
            "legs": [{"side": "long", "kind": "call", "strike": 170.0,
                      "expiration": "2026-10-02"},
                     {"side": "long", "kind": "put", "strike": 170.0,
                      "expiration": "2026-10-02"}],
            "expiration": "2026-10-02", "dte": 14, "composite_score": 55.0,
            "grade": "Marginal", "net_debit": 640.0, "live": True,
            "setup_key": "MU|LONG_STRADDLE|2026-10-02"}


def test_the_band_lists_the_scanners_other_structures_under_their_tab():
    """The Market Scanner's 0-DTE and Swing tabs also carry structures that are
    not credit spreads, in two lists of their own. They are the normalized
    shape - a ``legs`` list, no ``short_strike`` - so they must go through the
    same builder the Directional rows do, never the credit one."""
    env = _day_env()
    env["structures_swing"] = [_structure()]
    env["structures_0dte"] = [_structure("x0", "BULL_CALL", "Call Debit Spread")]
    rows = {r["id"]: r for r in sp.signal_band("MU", env, TODAY)["rows"]}
    assert set(rows) == {"s1", "x1", "x0"}
    assert rows["x1"]["list"] == "Swing" and rows["x0"]["list"] == "0-DTE"
    assert rows["x1"]["what"] == "Long Straddle"
    # The legs, as the Scanner prints them - not a blank or a '?' strike pair.
    assert rows["x1"]["strikes"] == "L 170.00C / L 170.00P"
    assert rows["x1"]["score"] == 55.0


def test_signals_for_reads_the_structure_lists():
    env = _day_env()
    env["structures_swing"] = [_structure()]
    got = {s["id"]: s["list"] for s in sf.signals_for("MU", env, TODAY)}
    assert got == {"s1": "signals_swing", "x1": "structures_swing"}


# ── #3: walls after the close ──────────────────────────────────────────────

_CACHED = {"put_wall": "cache", "call_wall": "cache"}
_FETCHED = {"put_wall": "fetch", "call_wall": "fetch"}


def _walls(**kw):
    return _facts(spot=105.0, flip=100.0, put_wall=90.0, call_wall=110.0, **kw)


def test_stale_gex_withholds_the_walls():
    f = _walls(net_gex=2.4e9)
    live = sp.structure_band(f, freshness="live", source=_CACHED)
    stale = sp.structure_band(f, freshness="stopped", source=_CACHED)
    assert live["pos"] is not None and live["put_wall"] == 90.0
    assert stale["pos"] is None and stale["put_wall"] is None
    assert stale["walls_withheld"] is True
    assert stale["withheld_reason"] == sp.WALLS_STALE


def test_fetched_walls_are_shown_while_the_collector_is_stopped():
    """19:00 CT, an off-watchlist name: the fetch read its chain seconds ago
    and the collector — which never drew these walls — is stopped. Withholding
    them "because the collector is not running" would be false twice."""
    s = sp.structure_band(_walls(), freshness="stopped", source=_FETCHED,
                          fetched_at="2026-09-18T19:00:05")
    assert s["pos"] is not None
    assert (s["put_wall"], s["call_wall"]) == (90.0, 110.0)
    assert s["walls_withheld"] is False
    assert s["walls_note"] == "walls fetched 19:00"


def test_fetched_walls_carry_no_note_when_the_fetch_time_is_unreadable():
    s = sp.structure_band(_walls(), freshness="live", source=_FETCHED,
                          fetched_at=None)
    assert s["walls_note"] == "walls fetched"


def test_cached_walls_carry_no_fetch_note():
    s = sp.structure_band(_walls(), freshness="live", source=_CACHED)
    assert s["walls_note"] == ""


def test_walls_of_unknown_source_are_gated_as_cached():
    # The conservative reading: with no provenance, the collector's rule holds.
    s = sp.structure_band(_walls(), freshness="stopped", source=None)
    assert s["pos"] is None and s["walls_withheld"] is True


def test_mixed_sources_gate_each_wall_on_its_own_and_draw_no_bar():
    """One wall from a stopped collector, one fetched just now. The fetched one
    is current and shown; the collector's is withheld. The BAR is not drawn:
    it would place spot between two walls read at different times, which is a
    geometry neither source ever saw."""
    src = {"put_wall": "cache", "call_wall": "fetch"}
    s = sp.structure_band(_walls(), freshness="stopped", source=src,
                          fetched_at="2026-09-18T14:32:00")
    assert s["pos"] is None
    assert s["put_wall"] is None and s["call_wall"] == 110.0
    assert s["walls_withheld"] is True
    assert s["withheld_reason"] == sp.WALLS_STALE
    assert s["walls_note"] == "walls fetched 14:32"


def test_mixed_sources_while_the_collector_is_live_draw_the_bar():
    src = {"put_wall": "cache", "call_wall": "fetch"}
    s = sp.structure_band(_walls(), freshness="live", source=src)
    assert s["pos"] is not None


def test_the_zero_grid_rule_still_gates_every_wall():
    for src in (_CACHED, _FETCHED):
        s = sp.structure_band(_walls(net_gex=0.0), freshness="live",
                              source=src)
        assert s["pos"] is None
        assert s["withheld_reason"] == sp.WALLS_ZERO_GRID


def test_a_fetched_zero_grid_says_why_it_has_no_walls():
    """Since fce4e7b the service publishes NO walls for an all-zero grid (index
    OI zeroed after hours) and carries net_gex = 0.0. With no wall value to
    gate, the band must still say why the walls are missing — an unexplained
    blank is what the Desk never shows."""
    f = _facts(spot=105.0, flip=100.0, net_gex=0.0)
    src = {"put_wall": None, "call_wall": None, "net_gex": "fetch"}
    s = sp.structure_band(f, freshness="stopped", source=src,
                          fetched_at="2026-09-18T19:00:05")
    assert s["pos"] is None
    assert s["walls_withheld"] is True
    assert s["withheld_reason"] == sp.WALLS_ZERO_GRID


def test_an_absent_net_gex_is_not_a_zero_grid():
    # Unknown is not zero: no net GEX and no walls claims nothing about a grid.
    f = _facts(spot=105.0, flip=100.0, net_gex=None)
    s = sp.structure_band(f, freshness="live",
                          source={"put_wall": None, "call_wall": None})
    assert s["walls_withheld"] is False
    assert s["withheld_reason"] == ""


def test_a_fetched_zero_net_gex_also_withholds_cached_walls():
    """Mixed source, deliberately conservative: the cache has walls but no net
    GEX, and the fetch fills net GEX with 0.0. The zero-grid rule reads the one
    net GEX the page has, so the cached walls are withheld too."""
    src = {"put_wall": "cache", "call_wall": "cache", "net_gex": "fetch"}
    s = sp.structure_band(_walls(net_gex=0.0), freshness="live", source=src)
    assert s["pos"] is None
    assert s["put_wall"] is None and s["call_wall"] is None
    assert s["withheld_reason"] == sp.WALLS_ZERO_GRID


def test_an_unknown_collector_age_is_not_called_stopped():
    """A cold gex_status means the age is UNKNOWN — the Desk says "Data age
    unknown" for it, never that the collector stopped."""
    s = sp.structure_band(_walls(), freshness="unknown", source=_CACHED)
    assert s["pos"] is None
    assert s["withheld_reason"] == sp.WALLS_AGE_UNKNOWN
    assert sp.WALLS_AGE_UNKNOWN != sp.WALLS_STALE
    assert "not running" not in sp.WALLS_AGE_UNKNOWN
    assert "age unknown" in sp.WALLS_AGE_UNKNOWN.lower()


def test_the_walls_follow_the_collectors_own_freshness():
    assert sp.gex_freshness({"last_ts": time.time() - 30}) == "live"
    assert sp.gex_freshness({"last_ts": time.time() - 3600}) == "stopped"
    assert sp.gex_freshness(None) == "unknown"     # never "live"
    assert sp.gex_freshness({}) == "unknown"


# ── minors ─────────────────────────────────────────────────────────────────


def test_the_page_uses_no_raw_tailwind_white():
    assert "text-white" not in _SRC


def test_importing_the_page_pulls_in_no_engine_service_or_main():
    """Transitive, in a fresh interpreter — the direct-import test above cannot
    see a module that arrives through a page it imports."""
    import subprocess
    import sys

    from test_live_main import _child_env   # the Central-clock child env
    webgui = pathlib.Path(sp.__file__).resolve().parents[1]
    code = (
        "import sys; sys.path[:0] = [%r, %r]\n"
        "import pages.symbol\n"
        "mods = set(sys.modules)\n"
        "bad = sorted(m for m in mods if m in ('main', 'sqlite3')"
        " or m.startswith(('services', 'scanner_engine', 'gex_', 'iv_analysis',"
        " 'options_calculator', 'strategy_scoring', 'scoring', 'schwab')))\n"
        "print(bad)\n"
        # redis is on the allow-list ONLY through shared.bus, which imports it
        "print('redis' not in mods or 'shared.bus' in mods)\n"
    ) % (str(webgui), str(webgui.parent))
    out = subprocess.run([sys.executable, "-c", code], capture_output=True,
                         text=True, cwd=str(webgui), timeout=180,
                         env=_child_env())
    assert out.returncode == 0, out.stderr
    bad, redis_via_bus = out.stdout.strip().splitlines()[-2:]
    assert bad == "[]", bad
    assert redis_via_bus == "True"


# ── registration, placement and privacy ────────────────────────────────────

def test_the_route_is_registered_as_a_shell_page():
    import main  # noqa: F401  -- importing registers the @ui.page routes
    from nicegui import Client
    assert "/symbol" in set(Client.page_routes.values())


def test_the_page_sits_in_the_caption_less_leading_block():
    import main
    caption, entries = main.NAV_SECTIONS[0]
    assert caption is None
    assert entries == [main._sec_page("/desk"), main._sec_page("/market"),
                       main._sec_page("/symbol")]


def test_the_page_is_published_read_only_at_ticker():
    # It looks nothing up and sends no command on either origin
    # (tests/test_snapshot_tiles.py), and is published at /ticker, never at
    # the private /symbol.
    import live_screens
    (s,) = [s for s in live_screens.SCREENS if s.private_route == "/symbol"]
    assert s.route == "/ticker" and s.module == "symbol" and s.symbol_param


def test_the_page_imports_no_engine_and_no_service():
    tree = ast.parse(_SRC)
    mods = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            mods.add(node.module or "")
    bad = {m for m in mods if m.startswith(("services", "sqlite3", "redis"))}
    assert not bad, bad


# ── the page's own look ─────────────────────────────────────────────────────

def test_the_page_loads_no_font_of_its_own():
    """The app face is the app's, injected once by both entrypoints."""
    assert "add_head_html" not in _SRC
