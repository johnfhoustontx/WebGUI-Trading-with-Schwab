"""The Symbol Snapshot board's figures, built from the live views and the store."""
import datetime as dt
import json
import time
from zoneinfo import ZoneInfo

import pytest

from pages import snapshot_facts as sn
from pages import symbol as symbol_page

NOW = dt.datetime(2026, 12, 28, 10, 42, 5, tzinfo=ZoneInfo("America/Chicago"))


def _matrix(**over):
    row = {"symbol": "TSLA", "spot": 393.0, "day_pct": 1.0, "flip": 388.5,
           "put_wall": 380.0, "call_wall": 400.0, "net_gex": 1.84e9,
           "atm_iv": 54.2, "gex_regime": "positive", "dealer_regime": "pinning",
           "call_prem": 300.0e6, "put_prem": 87.6e6}
    row.update(over)
    return {"rows": [row, {"symbol": "SPY", "spot": 600.0},
                     {"symbol": "$SPX", "spot": 6000.0}, {"symbol": "$VIX"}]}


def _profile(kind="stock"):
    fin = [{"period": str(y), "revenue": v * 1e9, "net_income": 3.22e9,
            "fcf": 3.30e9, "cash": 45.45e9, "debt": 16.45e9}
           for y, v in ((2021, 53.82), (2022, 81.46), (2023, 96.77),
                        (2024, 97.69), (2025, 94.83))]
    fin.append({"period": "TTM", "revenue": 103.57e9, "net_income": 3.22e9,
                "fcf": 3.30e9, "cash": 45.45e9, "debt": 16.45e9})
    return {"symbol": "TSLA",
            "profile": {"name": "Tesla", "kind": kind,
                        "sector": "Consumer Discretionary",
                        "industry": "Automobiles", "market_cap": 1.56e12,
                        "pe": 397.5, "eps": 0.91, "beta": 1.71, "high52": 489.09,
                        "low52": 297.38, "gross_margin": 19.3,
                        "operating_margin": 3.4, "short_pct_float": 1.45,
                        "eps_actual": 0.72, "eps_estimate": 0.58},
            "financials": fin if kind == "stock" else [],
            "performance": [] if kind == "stock" else [
                {"days": 21, "pct": 2.5}, {"days": 252, "pct": -4.0}]}


def _alert(i, side, strike, premium, ts):
    return {"id": f"a{i}", "ts": ts, "symbol": "TSLA", "type": "uoa",
            "side": side, "strike": strike, "expiry": "2027-01-09", "dte": 12,
            "volume": 5000, "oi": 1200, "vol_oi": 4.17, "premium": premium}


def _views(**over):
    ts = NOW.timestamp()
    d = {
        "options:matrix": _matrix(),
        "options:scan_funnel": {"symbols": {"TSLA": {
            "iv_rank": 62.0, "current_iv": 54.2, "hv_current": 44.8,
            "earnings_date": "2027-01-27"}}},
        "options:scan_day": None,
        "options:gex_status": {"last_ts": ts - 20},
        "options:flow_alerts": {"date": "2026-12-28", "alerts": [
            _alert(1, "call", 400.0, 4.2e6, ts - 300),
            _alert(2, "put", 380.0, 1.9e6, ts - 200),
            _alert(3, "call", 410.0, 6.75e6, ts - 100),
            _alert(4, "call", 405.0, 1.0e6, ts - 50)]},
        "sentiment:regime": None,
        "sentiment:bullbear": None,
        "market:held_quotes": {"quotes": {"TSLA": {
            "last": 393.52, "change": 4.18, "change_pct": 1.07}}},
        "trade:symbol_profile:TSLA": _profile(),
    }
    d.update(over)
    return d


def _board(symbol="TSLA", public=False, **over):
    return sn.board(symbol, _views(**over), public=public, now=NOW)


@pytest.fixture(autouse=True)
def _fresh_clock(monkeypatch):
    monkeypatch.setattr(time, "time", lambda: NOW.timestamp())


# ── the header ──────────────────────────────────────────────────────────────

def test_header_reads_the_quote_and_the_profile():
    h = _board()["header"]
    assert h["name"] == "Tesla (TSLA)"
    assert h["sector_line"] == "Consumer Discretionary / Automobiles"
    assert h["price"] == "$393.52"
    assert h["change"] == "+4.18 (+1.07%)"
    assert h["tone"] == "pos"
    assert h["low52"] == "$297.38" and h["high52"] == "$489.09"
    assert h["range_pct"] == pytest.approx(50.14, abs=0.05)
    assert h["metrics"] == [
        {"label": "Market cap", "value": "$1.56T"},
        {"label": "P/E (trailing)", "value": "397.50"},
        {"label": "EPS (trailing)", "value": "$0.91"},
        {"label": "Beta", "value": "1.71"},
        {"label": "Short interest", "value": "1.45%"}]


def test_price_falls_back_to_the_matrix_when_the_quote_is_missing():
    h = _board(**{"market:held_quotes": {"quotes": {}}})["header"]
    assert h["price"] == "$393.00" and h["change"] == "+1.00%"


def test_no_profile_reads_no_reading_and_still_draws_the_stage():
    b = _board(**{"trade:symbol_profile:TSLA": None})
    assert [m["value"] for m in b["header"]["metrics"]] == ["No reading"] * 5
    assert b["header"]["sector_line"] == ""
    assert b["header"]["name"] == "TSLA"
    assert b["stage"]["levels"]["flip"] == 388.5
    assert b["left"]["kind"] == "none"


def test_one_of_sector_and_industry_alone():
    p = _profile()
    p["profile"]["industry"] = None
    assert _board(**{"trade:symbol_profile:TSLA": p})["header"]["sector_line"] == \
        "Consumer Discretionary"


def test_an_index_shows_without_its_dollar():
    b = sn.board("$SPX", _views(), public=False, now=NOW)
    assert b["symbol"] == "$SPX" and b["display"] == "SPX"
    assert b["header"]["name"] == "SPX"


# ── not covered ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("raw", ["NOPE", "../etc", "X" * 200, "", None, "$VIX"])
def test_a_symbol_outside_the_held_set_is_not_covered(raw):
    b = sn.board(raw, _views(), public=False, now=NOW)
    assert b["state"] == "not_covered"
    assert set(b) == {"state", "symbol", "display"}


def test_lower_case_is_the_same_symbol():
    assert _board("tsla")["symbol"] == "TSLA"


def test_held_reads_the_shared_rule():
    assert sn.held("TSLA", _matrix(), ["$VIX"]) is True
    assert sn.held("$VIX", _matrix(), ["$VIX"]) is False
    assert sn.held("TSLA", None, []) is False


# ── the stage ───────────────────────────────────────────────────────────────

def test_stage_title_and_levels():
    s = _board()["stage"]
    assert s["title"] == "Price holds above the gamma flip, $6.48 under the call wall"
    assert s["levels"] == {"put_wall": 380.0, "flip": 388.5, "spot": 393.52,
                           "call_wall": 400.0}
    assert s["state"] == "live"
    assert "Net gamma +1.84B" in s["sub"]
    assert "+$5.02 / +1.29%" in s["sub"]


def test_below_the_flip_names_the_nearer_wall():
    s = _board(**{"market:held_quotes": {"quotes": {"TSLA": {
        "last": 382.0, "change": -6.0, "change_pct": -1.5}}}})["stage"]
    assert s["title"] == "Price sits below the gamma flip, $2.00 above the put wall"


def test_no_flip_is_no_dealer_levels():
    s = _board(**{"options:matrix": _matrix(flip=None, put_wall=None,
                                             call_wall=None, net_gex=None)})["stage"]
    assert s["title"] == "No dealer levels"
    assert s["levels"]["flip"] is None and s["levels"]["spot"] == 393.52


def test_expected_move_bars_span_the_price():
    bars = [b for b in _board()["stage"]["bars"] if b["kind"] == "move"]
    assert [b["label"] for b in bars] == ["Expected move (day)", "Expected move (week)"]
    day = bars[0]
    assert day["lo"] < 393.52 < day["hi"]
    assert day["hi"] - 393.52 == pytest.approx(393.52 - day["lo"])
    assert day["value"].startswith("±$")


def test_a_cold_options_feed_is_a_cold_stage():
    b = _board(**{"options:matrix": None})
    assert b["state"] == "cold"       # nothing says whether the symbol is held
    b = sn.board("TSLA", _views(**{"options:gex_status": None}), public=False, now=NOW)
    assert b["stage"]["state"] == "cold"
    assert b["stage"]["levels"]["put_wall"] is None     # walls withheld


def test_a_stopped_collector_is_a_stale_stage_with_its_time():
    last = NOW.timestamp() - 7200
    s = _board(**{"options:gex_status": {"last_ts": last}})["stage"]
    assert s["state"] == "stale"
    assert s["stamp"] == "Last reading 08:42"
    assert s["levels"]["call_wall"] is None


def test_minus_999_and_nan_are_no_reading():
    s = _board(**{"options:matrix": _matrix(flip=float("nan"), net_gex=-999.0,
                                             atm_iv=-999.0)})["stage"]
    assert s["levels"]["flip"] is None
    assert not [b for b in s["bars"] if b["kind"] == "move"]


def test_signals_become_bars_best_score_first(monkeypatch):
    rows = [{"id": "s1", "list": "Swing", "what": "Put credit spread",
             "strikes": "370.00/365.00", "score": 71},
            {"id": "s2", "list": "Swing", "what": "Iron condor",
             "strikes": "360.00/420.00", "score": 78},
            {"id": "s3", "list": "Directional", "what": "Call debit spread",
             "strikes": "395.00/405.00", "score": 64},
            {"id": "s4", "list": "0-DTE", "what": "Call credit spread",
             "strikes": "410.00/415.00", "score": 50}]
    raw = [{"id": "s1", "short_strike": 370.0, "long_strike": 365.0},
           {"id": "s2", "short_strike": 360.0, "long_strike": 355.0,
            "call_short": 420.0, "call_long": 425.0},
           {"id": "s3", "legs": [{"strike": 395.0}, {"strike": 405.0}]},
           {"id": "s4", "short_strike": 410.0, "long_strike": 415.0}]
    monkeypatch.setattr(symbol_page, "signal_band",
                        lambda symbol, env, today=None: {"state": "rows", "rows": rows})
    monkeypatch.setattr(sn.sf, "signals_for", lambda symbol, env, today=None: raw)
    bars = [b for b in _board()["stage"]["bars"] if b["kind"] == "signal"]
    assert [b["label"] for b in bars] == [
        "Swing, score 78", "Swing, score 71", "Directional, score 64"]
    assert bars[0]["value"] == "Iron condor 355.00/425.00"     # the bar's own ends
    assert bars[1]["value"] == "Put credit spread 365.00/370.00"
    assert (bars[0]["lo"], bars[0]["hi"]) == (355.0, 425.0)
    assert (bars[2]["lo"], bars[2]["hi"]) == (395.0, 405.0)


# ── the bottom-left card ────────────────────────────────────────────────────

def test_a_stock_shows_revenue():
    left = _board()["left"]
    assert left["kind"] == "revenue"
    assert left["title"] == "Revenue reaches $103.57B"
    assert [b["label"] for b in left["bars"]] == [
        "2021", "2022", "2023", "2024", "2025", "TTM"]
    assert left["bars"][-1] == {"label": "TTM", "value": "103.57",
                                "amount": 103.57e9, "current": True}
    rows = {r["label"]: r for r in left["rows"]}
    assert rows["Net income"]["value"] == "$3.22B"
    assert rows["Gross margin"]["value"] == "19.30%"
    assert rows["Debt"]["value"] == "$16.45B"
    assert rows["Net cash surplus"] == {"label": "Net cash surplus",
                                        "value": "+$29.00B", "tone": "pos"}
    assert rows["EPS vs estimate"]["value"] == "0.72 vs 0.58"


def test_the_eps_line_adds_the_record_when_the_profile_has_one():
    base = {"eps_actual": 0.33, "eps_estimate": 0.32}
    assert sn.eps_line({**base, "eps_beats": 3, "eps_quarters": 4}) == \
        "0.33 vs 0.32 · beat 3 of 4"
    assert sn.eps_line(base) == "0.33 vs 0.32"
    # One quarter is the first half again; a count that cannot be is not shown.
    assert sn.eps_line({**base, "eps_beats": 1, "eps_quarters": 1}) == "0.33 vs 0.32"
    assert sn.eps_line({**base, "eps_beats": 5, "eps_quarters": 4}) == "0.33 vs 0.32"
    assert sn.eps_line({"eps_beats": 3, "eps_quarters": 4}) == sn.NO_READING


def test_more_debt_than_cash_is_named_and_red():
    p = _profile()
    p["financials"][-1].update(cash=10e9, debt=16.45e9)
    rows = {r["label"]: r for r in
            _board(**{"trade:symbol_profile:TSLA": p})["left"]["rows"]}
    assert rows["Net debt"] == {"label": "Net debt", "value": "$6.45B", "tone": "neg"}


def test_a_fund_shows_price_performance_never_empty_revenue():
    left = _board(**{"trade:symbol_profile:TSLA": _profile("fund")})["left"]
    assert left["kind"] == "performance"
    assert left["title"] == "Price performance"
    assert left["bars"] == [
        {"label": "1 month", "value": "+2.50%", "amount": 2.5, "current": False},
        {"label": "1 year", "value": "-4.00%", "amount": -4.0, "current": False}]


def test_a_stock_with_no_filed_rows_has_no_card_data():
    p = _profile()
    p["financials"] = []
    left = _board(**{"trade:symbol_profile:TSLA": p})["left"]
    assert left["kind"] == "none" and left["bars"] == []


# ── volatility ──────────────────────────────────────────────────────────────

def test_volatility_card():
    v = _board()["vol"]
    assert v["title"] == "Volatility runs high"
    assert v["sub"] == "IV vs HV: 1.21x"
    assert v["rank"] == 62.0
    assert v["bars"] == [
        {"label": "Implied volatility (IV)", "value": "54.20", "pct": 54.2, "tone": "warm"},
        {"label": "Historical volatility (HV)", "value": "44.80", "pct": 44.8, "tone": "cool"},
        {"label": "IV rank (1-year)", "value": "No reading", "pct": None, "tone": "warm"}]


def test_volatility_without_a_reading():
    v = _board(**{"options:scan_funnel": None})["vol"]
    assert v["title"] == "No volatility reading" and v["rank"] is None


# ── flow ────────────────────────────────────────────────────────────────────

def test_flow_card_counts_sides_and_lists_the_newest():
    f = _board()["flow"]
    assert f["title"] == "Calls lead the flow"
    assert (f["calls"], f["puts"]) == (3, 1)
    assert f["big"] == "+$212.40M" and f["tone"] == "pos"
    assert f["sub"] == "Calls net premium"
    assert len(f["rows"]) == 3
    assert f["rows"][0] == {"kind": "Unusual volume", "what": "405.00 calls",
                            "tone": "pos", "when": "Jan 9", "premium": "$1.00M"}
    assert f["rows"][1]["what"] == "410.00 calls"
    assert f["chip"].startswith("Earnings Jan 27")


def test_no_alerts_today():
    f = _board(**{"options:flow_alerts": {"date": "2026-12-28", "alerts": []}})["flow"]
    assert f["title"] == "No flow alerts today"
    assert f["rows"] == [] and (f["calls"], f["puts"]) == (0, 0)


def test_the_public_board_drops_an_alert_the_service_marked_private(monkeypatch):
    from pages.options import flow
    monkeypatch.setattr(flow, "_hiding", lambda: True)
    views = _views()
    views["options:flow_alerts"]["alerts"][-1]["public"] = False
    f = sn.board("TSLA", views, public=True, now=NOW)["flow"]
    assert f["rows"][0]["what"] == "410.00 calls"
    assert (f["calls"], f["puts"]) == (2, 1)


# ── the whole board ─────────────────────────────────────────────────────────

def test_the_cases_are_empty_until_the_nightly_call_exists():
    b = _board()
    assert b["bull"]["lines"] == [] and b["bear"]["lines"] == []
    assert "reason" not in b          # each card carries its own


def test_as_of_and_state():
    b = _board()
    assert b["state"] == "ok" and b["as_of"] == "As of 10:42:05 CT"


def test_no_position_or_book_anywhere():
    text = json.dumps(_board()).lower()
    assert "position" not in text and "paper" not in text
    assert not [v for v in sn.views("TSLA", public=False)
                if "paper" in v or "captured" in v or "dossier" in v]


def test_the_public_views_are_the_private_ones_without_private_news():
    private, public = sn.views("TSLA", public=False), sn.views("TSLA", public=True)
    assert set(public) == set(private)
    assert "trade:symbol_profile:TSLA" in public
    assert "market:held_quotes" in public


def test_the_board_is_json_and_holds_no_nan():
    text = json.dumps(_board(**{"options:matrix": _matrix(flip=float("nan"))}),
                      allow_nan=False)
    assert "NaN" not in text


def test_only_this_symbols_alerts_are_formatted(monkeypatch):
    """A day can hold a thousand alerts; a board needs one symbol's."""
    from pages.options import flow
    seen = []
    real = flow.alert_rows
    monkeypatch.setattr(flow, "alert_rows",
                        lambda view, *a, **k: seen.append(len(view["alerts"])) or real(view, *a, **k))
    views = _views()
    mine = sum(1 for a in views["options:flow_alerts"]["alerts"] if a.get("symbol") == "TSLA")
    views["options:flow_alerts"]["alerts"] += [
        {"id": f"x{i}", "symbol": "AMD", "type": "crossover", "side": "call",
         "text": "AMD", "ts": i} for i in range(50)]
    sn.board("TSLA", views, public=False, now=NOW)
    assert seen and max(seen) == mine


def test_the_regime_line_is_its_words_never_the_whole_reading(monkeypatch):
    """Seen on prod: the Desk's regime reading is a dict, and the board printed
    all of it under the stage."""
    reading = {"word": "Trending", "arrow": "", "mixed": True,
               "line": "Trending · mixed", "tip": "Price is moving with persistence.",
               "committed_label": "trending", "confidence": 0.367, "direction": 0}
    monkeypatch.setattr(sn.sf._desk, "regime_display", lambda env: dict(reading))
    b = sn.board("TSLA", _views(**{"sentiment:regime": {"any": 1}}),
                 public=False, now=NOW)
    regime = [c for c in b["stage"]["context"] if c["label"] == "Regime"]
    assert regime == [{"label": "Regime", "value": "Trending · mixed"}]
    for c in b["stage"]["context"]:
        assert "{" not in c["value"] and "confidence" not in c["value"]


def test_a_regime_reading_with_no_words_is_no_line(monkeypatch):
    monkeypatch.setattr(sn.sf._desk, "regime_display", lambda env: {"word": "", "line": ""})
    b = sn.board("TSLA", _views(**{"sentiment:regime": {"any": 1}}),
                 public=False, now=NOW)
    assert not [c for c in b["stage"]["context"] if c["label"] == "Regime"]


# ── the bull and bear case ──────────────────────────────────────────────────

CASE = {"day": "2026-12-28", "bull": ["b1", "b2", "b3"],
        "bear": ["r1", "r2", "r3"], "verdict": "bull", "reason": "Calls lead."}
NOTE = "Case of Dec 28 · a model's read, not advice"


def _cased(**case):
    view = dict(_profile(), case={**CASE, **case})
    return _board(**{"trade:symbol_profile:TSLA": view})


def test_the_winning_card_is_checked_and_the_other_dimmed():
    b = _cased()
    assert b["bull"] == {"lines": ["b1", "b2", "b3"], "check": True,
                         "dim": False, "why": "Calls lead.", "date": NOTE}
    assert b["bear"] == {"lines": ["r1", "r2", "r3"], "check": False,
                         "dim": True, "why": "", "date": NOTE}
    b = _cased(verdict="bear")
    assert (b["bear"]["check"], b["bear"]["why"], b["bear"]["dim"]) == (
        True, "Calls lead.", False)
    assert (b["bull"]["check"], b["bull"]["why"], b["bull"]["dim"]) == (
        False, "", True)


def test_a_mixed_case_checks_neither_card_and_dims_neither():
    b = _cased(verdict="mixed")
    for side in ("bull", "bear"):
        assert b[side]["check"] is False and b[side]["dim"] is False
        assert b[side]["why"] == "Mixed: Calls lead."
        assert len(b[side]["lines"]) == 3


def test_no_case_is_two_empty_cards():
    b = _board()
    for side in ("bull", "bear"):
        assert b[side] == {"lines": [], "check": False, "dim": False,
                           "why": "", "date": ""}


@pytest.mark.parametrize("bad", [
    {"bull": "not a list"}, {"bear": [1, 2, 3]}, {"verdict": "moon"},
    {"day": "yesterday"}, {"bull": ["only one"]}])
def test_a_case_that_is_not_whole_is_not_shown(bad):
    b = _cased(**bad)
    assert b["bull"]["lines"] == [] and b["bear"]["lines"] == []
    assert not b["bull"]["check"] and not b["bear"]["check"]


# ── the logo ────────────────────────────────────────────────────────────────

def test_the_header_says_whether_the_symbol_has_a_logo():
    assert _board()["header"]["logo"] is False
    b = _board(**{"trade:symbol_logos": {"symbols": ["NVDA", "TSLA"]}})
    assert b["header"]["logo"] is True
    assert _board(**{"trade:symbol_logos": {"symbols": "TSLA"}})["header"]["logo"] is False
    assert sn.LOGOS in sn.views("TSLA", public=True)


# ── the pre-market and post-market move ─────────────────────────────────────

def test_the_header_names_the_extended_session_and_its_move():
    quotes = {"quotes": {"TSLA": {
        "last": 387.44, "change": -6.08, "change_pct": -1.54,
        "ext": {"session": "post", "pct": 0.31}}}}
    head = sn.board("TSLA", _views(**{sn.QUOTES: quotes}), public=False,
                    now=NOW)["header"]
    assert (head["ext"], head["ext_tone"]) == ("Post-market +0.31%", "pos")


def test_the_header_with_no_extended_move_shows_none():
    head = sn.board("TSLA", _views(), public=False, now=NOW)["header"]
    assert (head["ext"], head["ext_tone"]) == ("", "flat")


# -- the stage's gamma terrain -------------------------------------------------

def _terrain_view(**over):
    view = {"symbol": "TSLA", "date": "2026-12-28", "lo": 334.5, "hi": 452.5,
            "ts": NOW.timestamp() - 720,
            "rows": [{"exp": "2027-01-08", "dte": 11, "net": [1, 2]},
                     {"exp": "2027-01-15", "dte": 18, "net": [3, 4]}]}
    view.update(over)
    return view


def test_the_board_reads_its_own_terrain_view():
    assert "options:gamma_terrain:TSLA" in sn.views("TSLA", public=False)
    assert "options:gamma_terrain:TSLA" in sn.views("TSLA", public=True)
    t = _board(**{"options:gamma_terrain:TSLA": _terrain_view()})["stage"]["terrain"]
    assert (t["lo"], t["hi"], len(t["rows"])) == (334.5, 452.5, 2)
    assert t["smooth"] == sn._cfg.config()["terrain"]["smooth_bins"]
    assert t["smooth_rows"] == sn._cfg.config()["terrain"]["smooth_rows"]
    assert t["stamp"] == "Gamma terrain from the 10:30 scan"


def test_an_older_terrain_names_its_day():
    old = _terrain_view(ts=NOW.timestamp() - 3 * 86400)
    t = _board(**{"options:gamma_terrain:TSLA": old})["stage"]["terrain"]
    assert t["stamp"] == "Gamma terrain from Dec 25, 10:42"


def test_no_terrain_without_the_view_or_for_another_symbol():
    assert _board()["stage"]["terrain"] is None
    other = _terrain_view(symbol="SPY")
    assert _board(**{"options:gamma_terrain:TSLA": other})["stage"]["terrain"] is None
    assert _board(**{"options:gamma_terrain:TSLA": "x"})["stage"]["terrain"] is None


def test_the_terrain_switch_turns_it_off(monkeypatch):
    conf = sn._cfg.config()
    conf["terrain"]["enabled"] = False
    monkeypatch.setattr(sn._cfg, "config", lambda: conf)
    board = _board(**{"options:gamma_terrain:TSLA": _terrain_view()})
    assert board["stage"]["terrain"] is None
