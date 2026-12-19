"""Gathering the market context for the vetted shadow (``idea_context_inputs.gather``).

Every read is its own guard: a failed or missing view is that key ``None``."""
import copy
import datetime as dt
import sqlite3
from zoneinfo import ZoneInfo

import pytest

import repo_paths
from services.options_svc import alert_log, idea_context, idea_context_inputs as G
from shared import paper_limits

_CT = ZoneInfo("America/Chicago")
NOW = dt.datetime(2026, 12, 21, 10, 35, tzinfo=_CT)
TODAY = "2026-12-21"


class _Env:
    def __init__(self, payload):
        self.payload = payload


class _Bus:
    def __init__(self, caches, broken=()):
        self.caches, self.broken = dict(caches), set(broken)

    def cache_get(self, key):
        if key in self.broken:
            raise RuntimeError("redis down")
        return _Env(self.caches[key]) if key in self.caches else None


def cfg():
    return copy.deepcopy(paper_limits.idea_context())


@pytest.fixture(autouse=True)
def stores(tmp_path, monkeypatch):
    """No view of the real market-state, breadth or alert stores."""
    monkeypatch.setattr(repo_paths, "MARKET_STATE_HISTORY_DB", tmp_path / "market_state.db")
    monkeypatch.setattr(repo_paths, "BREADTH_DB", tmp_path / "breadth.db")
    monkeypatch.setattr(alert_log, "DB_PATH", tmp_path / "alert_log.db")
    return tmp_path


def _state_db(path, rows):
    conn = sqlite3.connect(str(path))
    conn.execute("CREATE TABLE market_state (date TEXT PRIMARY KEY, "
                 "committed_state TEXT, direction_score REAL, aggression REAL, "
                 "components TEXT)")
    conn.executemany("INSERT INTO market_state (date, committed_state) VALUES (?, ?)", rows)
    conn.commit()
    conn.close()


def _breadth_db(path, rows):
    conn = sqlite3.connect(str(path))
    conn.execute("CREATE TABLE daily (series TEXT NOT NULL, day TEXT NOT NULL, "
                 "value REAL NOT NULL, source TEXT NOT NULL, PRIMARY KEY (series, day))")
    conn.executemany("INSERT INTO daily VALUES (?, ?, ?, 'x')", rows)
    conn.commit()
    conn.close()


def test_prior_state_is_last_day_before_today(stores):
    _state_db(stores / "market_state.db",
              [("2026-12-17", "lack_of_bullishness"), ("2026-12-18", "lack_of_bearishness"),
               (TODAY, "bullish")])
    ctx = G.gather(_Bus({}), NOW, cfg(), {}, ["SPY"])
    assert ctx["prior_state"] == "lack_of_bearishness"


def test_prior_up_share_is_last_day_before_today(stores):
    _breadth_db(stores / "breadth.db",
                [("nyse_up_share", "2026-12-17", 0.3), ("nyse_up_share", "2026-12-18", 0.7),
                 ("nyse_up_share", TODAY, 0.9), ("other", "2026-12-18", 0.1)])
    ctx = G.gather(_Bus({}), NOW, cfg(), {}, ["SPY"])
    assert ctx["prior_up_share"] == 0.7


def test_missing_stores_give_none(stores):
    ctx = G.gather(_Bus({}), NOW, cfg(), {}, ["SPY"])
    assert ctx["prior_state"] is None and ctx["prior_up_share"] is None
    assert ctx["alerts"] == {}


def test_market_read_from_yesterday_dropped(stores):
    old = {"date": "2026-12-18", "rows": []}
    assert G.gather(_Bus({"cache:market:read": old}), NOW, cfg(), {}, [])["market_read"] is None
    new = {"date": TODAY, "rows": [{"verdict": "tailwind"}]}
    assert G.gather(_Bus({"cache:market:read": new}), NOW, cfg(), {}, [])["market_read"] == new


def test_failed_view_read_is_none(stores):
    bus = _Bus({"cache:sentiment:regime": {"committed_label": "calm"}},
               broken=("cache:sentiment:regime", "cache:options:matrix"))
    ctx = G.gather(bus, NOW, cfg(), {}, ["SPY"])
    assert ctx["regime_key"] is None and ctx["board"] is None


def test_regime_and_state_keys(stores):
    scan = {"sentiment_regime": {"active": True, "allow_ccs": False}}
    bus = _Bus({"cache:sentiment:regime": {"committed_label": "choppy"},
                "cache:sentiment:composite": {"derived": {"trend": {"state": "bullish"}}}})
    ctx = G.gather(bus, NOW, cfg(), scan, [])
    assert ctx["regime_verdict"] == scan["sentiment_regime"]
    assert ctx["regime_key"] == "choppy" and ctx["current_state"] == "bullish"


def test_momentum_sector_and_board_keys(stores):
    momentum = {"levels": {
        "stock": [{"symbol": "NVDA", "percentile": 91.0}, {"symbol": "XOM", "percentile": 12.0}],
        "sector": [{"label": "Information Technology", "symbol": "XLK", "percentile": 77.0}]}}
    sectors = {"sector": {"quotes": {"XLK": {"change_pct": 1.25}}}}
    rotation = {"assessment": {"sectors": [{"etf": "XLK", "quadrant": "Leading"}]}}
    matrix = {"rows": [{"symbol": "NVDA", "trend_state": "strong_up", "gex_regime": "above"},
                       {"symbol": "XOM", "trend_state": "flat", "gex_regime": "na"}]}
    bus = _Bus({"cache:sentiment:momentum": momentum, "cache:sentiment:sectors": sectors,
                "cache:sentiment:rotation": rotation, "cache:options:matrix": matrix})
    ctx = G.gather(bus, NOW, cfg(), {}, ["NVDA", "SPY"])
    assert ctx["stock_momentum"] == {"NVDA": 91.0, "XOM": 12.0}
    assert ctx["sector_of"]["NVDA"] == "Information Technology"
    assert ctx["sector_of"]["SPY"] == "INDEX"
    assert ctx["sector_readings"]["Information Technology"] == {
        "day_pct": 1.25, "momentum_pct": 77.0, "quadrant": "leading"}
    assert ctx["board"]["NVDA"]["trend_state"] == "strong_up"


def _alert(i, typ, side, ts, symbol="NVDA", **more):
    return {"id": i, "type": typ, "side": side, "symbol": symbol, "ts": ts,
            "text": "x", **more}


def test_alerts_window_and_symbols():
    ts = int(NOW.timestamp())
    alert_log.record([_alert("a1", "crossover", "calls_over", ts - 600),
                      _alert("a2", "crossover", "puts_over", ts - 4 * 3600),
                      _alert("a3", "crossover", "calls_over", ts - 60, symbol="AMD")])
    ctx = G.gather(_Bus({}), NOW, cfg(), {}, ["NVDA"])
    assert [a["alert_id"] for a in ctx["alerts"]["NVDA"]] == ["a1"]
    assert "AMD" not in ctx["alerts"]


def test_real_flow_sides_shape_gives_a_direction():
    """A producer-shaped ``cache:options:flow_sides`` view, through ``gather``, reads."""
    ts = int(NOW.timestamp())
    alert_log.record([_alert("u1", "uoa", "call", ts - 300)])
    view = {"date": TODAY, "public": False, "contracts": {
        "u1": {"poll": {"bought": 90.0, "sold": 10.0, "unlabelled": 0.0},
               "stream": {"bought": 0.0, "sold": 0.0, "unlabelled": 0.0},
               "volume": 100.0, "at_alert": 100.0, "side": "call",
               "osi": "NVDA  261224C00150000"}}}
    c = cfg()
    ctx = G.gather(_Bus({"cache:options:flow_sides": view}), NOW, c, {}, ["NVDA"])
    assert ctx["sides"] == view["contracts"]
    alert = ctx["alerts"]["NVDA"][0]
    assert idea_context.alert_direction(alert, ctx["sides"], c["flow_side_share"]) == 1
