"""The daily refresh of the Symbol Snapshot's stored figures, and its views."""
import asyncio
import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from services.trade_svc import scheduler
from services.trade_svc import symbol_profile as sp
from services.trade_svc import symbol_profile_store as store
from shared.bus import Bus

CT = ZoneInfo("America/Chicago")

RAW = {"marketCap": 1.56e12, "peRatio": 397.5, "epsTTM": 0.91, "beta": 1.71,
       "high52": 489.09, "low52": 297.38, "sharesOutstanding": 3.2e9,
       "grossMarginTTM": 19.3, "operatingMarginTTM": 3.4,
       "netProfitMarginTTM": 3.1, "shortIntToFloat": 0.0,
       "marketCapFloat": 2.8e9}
LISTING = {"name": "Tesla", "sector": "Consumer Discretionary",
           "industry": "Automobiles"}


def ct(text):
    return dt.datetime.fromisoformat(text).replace(tzinfo=CT)


# ── pure builders ───────────────────────────────────────────────────────────

def test_profile_fields_maps_schwab_names():
    f = sp.profile_fields("TSLA", RAW, 1.45, LISTING, {"actual": 0.72, "estimate": 0.58})
    assert f == {
        "name": "Tesla", "kind": "stock", "sector": "Consumer Discretionary",
        "industry": "Automobiles", "market_cap": 1.56e12, "pe": 397.5,
        "eps": 0.91, "beta": 1.71, "high52": 489.09, "low52": 297.38,
        "shares": 3.2e9, "gross_margin": 19.3, "operating_margin": 3.4,
        "net_margin": 3.1, "short_pct_float": 1.45, "eps_actual": 0.72,
        "eps_estimate": 0.58, "eps_beats": None, "eps_quarters": None}


def test_profile_fields_carries_the_earnings_record():
    f = sp.profile_fields("TSLA", RAW, 1.45, LISTING,
                          {"actual": 0.72, "estimate": 0.58, "beats": 3, "quarters": 4})
    assert (f["eps_beats"], f["eps_quarters"]) == (3, 4)
    f = sp.profile_fields("TSLA", RAW, 1.45, LISTING,
                          {"actual": 0.72, "estimate": 0.58, "beats": True, "quarters": -1})
    assert (f["eps_beats"], f["eps_quarters"]) == (None, None)


def test_the_earnings_record_counts_only_quarters_with_both_figures():
    rows = [(0.33, 0.32), (0.40, None), (0.27, 0.30), (0.50, 0.50), (0.61, 0.55),
            (0.90, 0.10)]
    assert sp.eps_record(rows, 4) == {"actual": 0.33, "estimate": 0.32,
                                      "beats": 2, "quarters": 4}
    assert sp.eps_record([(0.33, None)], 4) == {"actual": 0.33, "estimate": None,
                                                "beats": None, "quarters": None}
    assert sp.eps_record([], 4) is None


class _EpsStore:
    def close(self):
        pass


def _eps_seams(monkeypatch, *, due, listed, budget=20, key="k"):
    from services.trade_svc import earnings_history as eh
    asked, waits = [], []
    monkeypatch.setattr(sp, "_eps_db", lambda: _EpsStore())
    monkeypatch.setattr(sp, "_listing", lambda s: {"name": s} if s in listed else None)
    monkeypatch.setattr(eh, "api_key", lambda: key)
    monkeypatch.setattr(eh, "is_due", lambda conn, s: s in due)
    monkeypatch.setattr(eh, "budget_left", lambda conn: budget - len(asked))
    monkeypatch.setattr(eh, "refresh", lambda conn, s: asked.append(s))
    return asked, waits


def test_the_earnings_refresh_asks_one_at_a_time_up_to_the_days_limit(monkeypatch):
    symbols = ["AAA", "SPY", "$SPX", "BBB", "CCC", "DDD", "EEE", "FFF"]
    asked, waits = _eps_seams(monkeypatch, due=set(symbols),
                              listed={"AAA", "BBB", "CCC", "DDD", "EEE", "FFF"})
    assert sp.refresh_eps(symbols, sleep=waits.append) == 4
    # A fund (not listed) and an index are never asked for; the pause sits
    # BETWEEN two calls, so four calls wait three times.
    assert asked == ["AAA", "BBB", "CCC", "DDD"]
    assert waits == [15, 15, 15]


def test_the_earnings_refresh_skips_a_stock_that_is_not_due(monkeypatch):
    asked, waits = _eps_seams(monkeypatch, due={"BBB"}, listed={"AAA", "BBB"})
    assert sp.refresh_eps(["AAA", "BBB"], sleep=waits.append) == 1
    assert asked == ["BBB"] and waits == []


def test_the_earnings_refresh_stops_at_the_vendor_budget(monkeypatch):
    asked, waits = _eps_seams(monkeypatch, due={"AAA", "BBB"},
                              listed={"AAA", "BBB"}, budget=1)
    assert sp.refresh_eps(["AAA", "BBB"], sleep=waits.append) == 1
    assert asked == ["AAA"]


def test_the_earnings_refresh_asks_nothing_without_a_key(monkeypatch):
    asked, waits = _eps_seams(monkeypatch, due={"AAA"}, listed={"AAA"}, key="")
    assert sp.refresh_eps(["AAA"], sleep=waits.append) == 0
    assert asked == [] and waits == []


def test_schwabs_short_interest_sentinel_is_never_used():
    f = sp.profile_fields("TSLA", RAW, None, LISTING, None)
    assert f["short_pct_float"] is None
    assert f["eps_actual"] is None and f["eps_estimate"] is None


def test_a_dollar_symbol_is_an_index_and_an_unlisted_one_a_fund():
    assert sp.profile_fields("$SPX", None, None, None, None)["kind"] == "index"
    assert sp.profile_fields("SPY", RAW, None, None, None)["kind"] == "fund"
    assert sp.profile_fields("TSLA", RAW, None, LISTING, None)["kind"] == "stock"


def test_missing_and_unusable_figures_are_none():
    f = sp.profile_fields("TSLA", {"peRatio": float("nan"), "beta": "high",
                                   "marketCap": True}, None, LISTING, None)
    assert f["pe"] is None and f["beta"] is None and f["market_cap"] is None
    assert f["eps"] is None


def test_performance_rows():
    closes = [100.0] * 252 + [110.0]
    assert sp.performance_rows(closes, [21, 252]) == [
        {"days": 21, "pct": pytest.approx(10.0)},
        {"days": 252, "pct": pytest.approx(10.0)}]


def test_a_period_longer_than_the_history_is_none():
    assert sp.performance_rows([100.0, 110.0], [1, 21]) == [
        {"days": 1, "pct": pytest.approx(10.0)}, {"days": 21, "pct": None}]
    assert sp.performance_rows([], [21]) == [{"days": 21, "pct": None}]
    assert sp.performance_rows([0.0, 5.0], [1]) == [{"days": 1, "pct": None}]


# ── the held list ───────────────────────────────────────────────────────────

def _bus_with_matrix(symbols):
    bus = Bus()
    bus.cache_set("cache:options:matrix",
                  {"rows": [{"symbol": s} for s in symbols]})
    return bus


def test_held_symbols_are_the_matrix_rows_less_the_excluded(monkeypatch):
    monkeypatch.setattr(sp.cfg, "config", lambda: {"scope": {"exclude": ["$VIX"]}})
    assert sp.held_symbols(_bus_with_matrix(["$SPX", "$VIX", "TSLA", "TSLA"])) == [
        "$SPX", "TSLA"]


def test_no_matrix_is_no_held_symbols():
    assert sp.held_symbols(Bus()) == []


# ── refresh ─────────────────────────────────────────────────────────────────

@pytest.fixture
def seams(monkeypatch):
    calls = {"fund": [], "fin": [], "closes": []}

    def fundamentals(symbol):
        calls["fund"].append(symbol)
        if symbol == "BAD":
            raise OSError("proxy down")
        return None if symbol.startswith("$") else dict(RAW)

    def financials(symbol, years):
        calls["fin"].append(symbol)
        return [{"period": "2025", "revenue": 1.0, "net_income": 1.0,
                 "fcf": None, "cash": None, "debt": None}]

    def closes(symbol):
        calls["closes"].append(symbol)
        return [100.0] * 252 + [110.0]

    monkeypatch.setattr(sp, "_fundamentals", fundamentals)
    monkeypatch.setattr(sp, "_financials", financials)
    monkeypatch.setattr(sp, "_closes", closes)
    monkeypatch.setattr(sp, "_short", lambda symbol, float_shares: 1.45)
    monkeypatch.setattr(sp, "_eps", lambda symbol: None)
    monkeypatch.setattr(sp, "_listing",
                        lambda symbol: LISTING if symbol in ("TSLA", "BAD") else None)
    return calls


def test_refresh_stores_each_symbol(tmp_path, seams):
    conn = store.init_db(tmp_path / "p.db")
    assert sp.refresh(conn, ["TSLA", "SPY", "$SPX"], today="2026-12-28") == 3
    tsla, spy, spx = (store.get(conn, s) for s in ("TSLA", "SPY", "$SPX"))
    assert tsla["profile"]["kind"] == "stock" and tsla["profile"]["pe"] == 397.5
    assert tsla["financials"][0]["period"] == "2025"
    assert spy["profile"]["kind"] == "fund" and spy["financials"] == []
    assert spx["profile"]["kind"] == "index" and spx["profile"]["pe"] is None
    assert spx["performance"][0] == {"days": 21, "pct": pytest.approx(10.0)}
    assert store.last_run_day(conn) == "2026-12-28"


def test_financials_are_fetched_for_stocks_only_and_only_when_old(tmp_path, seams):
    conn = store.init_db(tmp_path / "p.db")
    sp.refresh(conn, ["TSLA", "SPY"], today="2026-12-28")
    assert seams["fin"] == ["TSLA"]
    sp.refresh(conn, ["TSLA"], today="2026-12-30")          # 2 days: still fresh
    assert seams["fin"] == ["TSLA"]
    sp.refresh(conn, ["TSLA"], today="2027-01-05")          # 8 days: due
    assert seams["fin"] == ["TSLA", "TSLA"]


def test_a_failed_financials_fetch_keeps_the_old_rows(tmp_path, seams, monkeypatch):
    conn = store.init_db(tmp_path / "p.db")
    sp.refresh(conn, ["TSLA"], today="2026-12-01")
    monkeypatch.setattr(sp, "_financials", lambda symbol, years: None)
    sp.refresh(conn, ["TSLA"], today="2026-12-28")
    assert store.get(conn, "TSLA")["financials"][0]["period"] == "2025"
    assert store.financials_day(conn, "TSLA") == "2026-12-01"


def test_one_failing_symbol_does_not_stop_the_others(tmp_path, seams, monkeypatch):
    seen = []
    monkeypatch.setattr(sp._degrade, "degraded",
                        lambda area, **kw: seen.append((area, kw.get("detail"))))
    conn = store.init_db(tmp_path / "p.db")
    assert sp.refresh(conn, ["BAD", "TSLA"], today="2026-12-28") == 1
    assert store.get(conn, "BAD") is None
    assert store.get(conn, "TSLA")["profile"]["pe"] == 397.5
    assert seen == [("trade.symbol_profile", "BAD")]


def test_nothing_stored_does_not_mark_the_day(tmp_path, seams):
    conn = store.init_db(tmp_path / "p.db")
    assert sp.refresh(conn, ["BAD"], today="2026-12-28") == 0
    assert store.last_run_day(conn) is None


# ── publish ─────────────────────────────────────────────────────────────────

def test_publish_writes_one_view_per_symbol_and_the_tiles(tmp_path, seams):
    conn = store.init_db(tmp_path / "p.db")
    sp.refresh(conn, ["TSLA", "SPY"], today="2026-12-28")
    bus = Bus()
    sp.publish(bus, conn, ["TSLA", "SPY", "NVDA"])
    view = bus.cache_get("cache:trade:symbol_profile:TSLA").payload
    assert view["profile"]["pe"] == 397.5 and view["symbol"] == "TSLA"
    assert bus.cache_get("cache:trade:symbol_profile:NVDA") is None
    tiles = bus.cache_get("cache:trade:symbol_tiles").payload
    assert tiles == {"symbols": [
        {"symbol": "TSLA", "name": "Tesla", "kind": "stock",
         "sector": "Consumer Discretionary", "industry": "Automobiles",
         "verdict": None},
        {"symbol": "SPY", "name": None, "kind": "fund", "sector": None,
         "industry": None, "verdict": None},
        {"symbol": "NVDA", "name": None, "kind": None, "sector": None,
         "industry": None, "verdict": None}]}


def test_a_tile_carries_a_bull_or_bear_verdict_and_never_mixed(tmp_path):
    conn = store.init_db(tmp_path / "p.db")
    case = {"bull": ["a", "b", "c"], "bear": ["d", "e", "f"], "reason": "r"}
    for sym, verdict in (("TSLA", "bull"), ("NVDA", "bear"), ("AMD", "mixed")):
        store.put_profile(conn, sym, {"kind": "stock"}, "2026-12-28")
        store.put_case(conn, sym, "2026-12-28", {**case, "verdict": verdict}, [])
    bus = Bus()
    sp.publish(bus, conn, ["TSLA", "NVDA", "AMD"])
    tiles = bus.cache_get("cache:trade:symbol_tiles").payload["symbols"]
    assert [t["verdict"] for t in tiles] == ["bull", "bear", None]
    assert bus.cache_get(sp.view_key("AMD")).payload["case"]["verdict"] == "mixed"


# ── the scheduler step ──────────────────────────────────────────────────────

class _Step:
    def __init__(self, monkeypatch, *, now, ran=None, stored=3, enabled=True):
        self.now, self.ran, self.stored = now, ran, stored
        self.calls, self.published, self.memo, self.mono = 0, 0, {}, 0.0
        self.held = 3
        self.bus = object()
        monkeypatch.setattr(scheduler, "_utcnow", lambda: self.now)
        monkeypatch.setattr(scheduler, "_monotonic", lambda: self.mono)
        monkeypatch.setattr(scheduler, "profile_config", lambda: {
            "enabled": enabled, "at": "06:50", "retry_min": 15})
        monkeypatch.setattr(scheduler, "_profile_ran", lambda: self.ran)
        monkeypatch.setattr(scheduler, "_profile_refresh", self.refresh)
        monkeypatch.setattr(scheduler, "_profile_publish", self.publish)

    def refresh(self, bus):
        assert bus is self.bus
        self.calls += 1
        if isinstance(self.stored, Exception):
            raise self.stored
        return self.stored

    def publish(self, bus):
        self.published += 1
        return self.held

    def step(self):
        async def go():
            await scheduler.profile_step(asyncio.get_running_loop(), self.bus, self.memo)
        asyncio.run(go())


def test_the_refresh_runs_once_a_trading_day_at_its_time(monkeypatch):
    s = _Step(monkeypatch, now=ct("2026-12-07 06:49"))
    s.step()
    assert s.calls == 0
    s.now = ct("2026-12-07 06:50")
    s.step(), s.step()
    assert s.calls == 1 and s.memo["ran"] == "2026-12-07"
    s.now = ct("2026-12-12 09:00")                           # Saturday
    s.step()
    assert s.calls == 1
    s.now = ct("2026-11-26 09:00")                           # Thanksgiving
    s.step()
    assert s.calls == 1


def test_a_store_already_refreshed_today_is_not_refreshed_again(monkeypatch):
    s = _Step(monkeypatch, now=ct("2026-12-07 09:00"), ran="2026-12-07")
    s.step()
    assert s.calls == 0 and s.memo["ran"] == "2026-12-07"


def test_the_first_pass_publishes_the_store_even_when_nothing_is_due(monkeypatch):
    """A restart, or a restore: Redis is empty and the store is not."""
    s = _Step(monkeypatch, now=ct("2026-12-12 09:00"))       # Saturday
    s.step(), s.step()
    assert s.published == 1 and s.calls == 0


def test_a_refresh_that_stored_nothing_is_retried_after_retry_min(monkeypatch):
    s = _Step(monkeypatch, now=ct("2026-12-07 07:00"), stored=0)
    s.step()
    s.mono = 14 * 60
    s.step()
    assert s.calls == 1
    s.mono = 15 * 60
    s.step()
    assert s.calls == 2


def test_a_raising_refresh_never_escapes(monkeypatch):
    s = _Step(monkeypatch, now=ct("2026-12-07 07:00"), stored=RuntimeError("x"))
    s.step()
    assert s.calls == 1 and "ran" not in s.memo


def test_disabled_never_refreshes(monkeypatch):
    s = _Step(monkeypatch, now=ct("2026-12-07 07:00"), enabled=False)
    s.step()
    assert s.calls == 0


def test_the_first_publish_is_tried_again_until_the_held_set_is_known(monkeypatch):
    """Every service starting together: the options matrix is not there yet.
    An empty publish must not be the last one until tomorrow's refresh."""
    s = _Step(monkeypatch, now=ct("2026-12-12 09:00"))       # Saturday
    s.held = 0
    s.step(), s.step()
    assert s.published == 2
    s.held = 4
    s.step(), s.step()
    assert s.published == 3


def test_a_future_is_its_own_kind():
    assert sp.profile_fields("/ES", None, None, None, None)["kind"] == "future"


def test_a_symbol_whose_rows_cannot_be_stored_does_not_stop_the_others(
        tmp_path, seams, monkeypatch):
    """Seen on prod: one company's financial rows broke a store constraint and
    the whole refresh died on it, so nothing after it was stored or published."""
    seen = []
    monkeypatch.setattr(sp._degrade, "degraded",
                        lambda area, **kw: seen.append((area, kw.get("detail"))))
    dup = {"period": "2022", "revenue": 1.0, "net_income": 1.0,
           "fcf": None, "cash": None, "debt": None}
    monkeypatch.setattr(sp, "_financials", lambda symbol, years: (
        [dup, dict(dup)] if symbol == "BAD" else [dict(dup, period="2025")]))
    monkeypatch.setattr(sp, "_fundamentals", lambda symbol: dict(RAW))
    conn = store.init_db(tmp_path / "p.db")
    assert sp.refresh(conn, ["BAD", "TSLA"], today="2026-12-28") == 2
    assert store.get(conn, "BAD")["profile"]["pe"] == 397.5     # its profile stored
    assert store.financials_day(conn, "BAD") is None            # asked again tomorrow
    assert store.get(conn, "TSLA")["financials"][0]["period"] == "2025"
    assert seen == [("trade.symbol_financials", "BAD")]


# ── the nightly case and the logos, in the background ───────────────────────

class _Done:
    def is_alive(self):
        return False


class _Background:
    """Drives ``case_step`` / ``logos_step`` with the thread run inline."""

    def __init__(self, monkeypatch, *, now, enabled=True):
        self.now, self.mono, self.memo, self.bus = now, 0.0, {}, object()
        self.case_calls, self.logo_calls = 0, 0
        self.case_done, self.logos_held, self.case_ran = "today", 5, None
        self.inline = True
        monkeypatch.setattr(scheduler, "_utcnow", lambda: self.now)
        monkeypatch.setattr(scheduler, "_monotonic", lambda: self.mono)
        monkeypatch.setattr(scheduler, "case_config", lambda: {
            "enabled": enabled, "at": "16:30"})
        monkeypatch.setattr(scheduler, "logos_config", lambda: {"enabled": enabled})
        monkeypatch.setattr(scheduler, "profile_config", lambda: {
            "enabled": True, "at": "06:50", "retry_min": 15})
        monkeypatch.setattr(scheduler, "_case_ran", lambda: self.case_ran)
        monkeypatch.setattr(scheduler, "_case_job", self._case)
        monkeypatch.setattr(scheduler, "_logos_job", self._logos)
        monkeypatch.setattr(scheduler, "_start", self._start)

    def _start(self, target):
        if self.inline:
            target()
            return _Done()
        self.pending = target

        class Running:
            def is_alive(self):
                return True
        return Running()

    def _case(self, bus):
        assert bus is self.bus
        self.case_calls += 1
        if isinstance(self.case_done, Exception):
            raise self.case_done
        if self.case_done == "today":
            return scheduler._local(self.now).date().isoformat()
        return self.case_done

    def _logos(self, bus):
        self.logo_calls += 1
        return self.logos_held

    def case(self):
        async def go():
            await scheduler.case_step(asyncio.get_running_loop(), self.bus, self.memo)
        asyncio.run(go())

    def logos(self):
        async def go():
            await scheduler.logos_step(asyncio.get_running_loop(), self.bus, self.memo)
        asyncio.run(go())


def test_the_case_runs_once_a_trading_day_after_its_time(monkeypatch):
    b = _Background(monkeypatch, now=ct("2026-12-07 16:29"))
    b.case()
    assert b.case_calls == 0
    b.now = ct("2026-12-07 16:30")
    b.case(), b.case(), b.case()
    assert b.case_calls == 1 and b.memo["ran"] == "2026-12-07"
    b.now = ct("2026-12-12 17:00")                           # Saturday
    b.case()
    b.now = ct("2026-11-26 17:00")                           # Thanksgiving
    b.case()
    assert b.case_calls == 1


def test_a_case_pass_the_store_says_ran_today_is_not_run_again(monkeypatch):
    b = _Background(monkeypatch, now=ct("2026-12-07 18:00"))
    b.case_ran = "2026-12-07"
    b.case()
    assert b.case_calls == 0 and b.memo["ran"] == "2026-12-07"


def test_the_case_is_not_started_twice_while_it_is_still_running(monkeypatch):
    b = _Background(monkeypatch, now=ct("2026-12-07 16:30"))
    b.inline = False
    b.case(), b.case(), b.case()
    assert b.case_calls == 0 and hasattr(b, "pending")
    assert "ran" not in b.memo


def test_a_case_pass_left_open_is_tried_again_after_retry_min(monkeypatch):
    b = _Background(monkeypatch, now=ct("2026-12-07 16:30"))
    b.case_done = None                                       # Claude was down
    b.case()
    b.mono = 14 * 60
    b.case()
    assert b.case_calls == 1
    b.mono = 15 * 60
    b.case()
    assert b.case_calls == 2 and "ran" not in b.memo


def test_a_case_job_that_raises_never_escapes_and_is_retried(monkeypatch):
    b = _Background(monkeypatch, now=ct("2026-12-07 16:30"))
    b.case_done = RuntimeError("boom")
    b.case()
    b.mono = 15 * 60
    b.case()
    assert b.case_calls == 2


def test_a_switched_off_case_never_runs(monkeypatch):
    b = _Background(monkeypatch, now=ct("2026-12-07 17:00"), enabled=False)
    b.case()
    assert b.case_calls == 0


def test_logos_are_put_on_the_bus_at_start_and_once_a_day(monkeypatch):
    b = _Background(monkeypatch, now=ct("2026-12-12 03:00"))  # any day, any hour
    b.logos(), b.logos()
    assert b.logo_calls == 1 and b.memo["day"] == "2026-12-12"
    b.now = ct("2026-12-13 00:01")
    b.logos()
    assert b.logo_calls == 2


def test_logos_wait_for_the_held_set(monkeypatch):
    b = _Background(monkeypatch, now=ct("2026-12-12 03:00"))
    b.logos_held = 0                                         # no matrix yet
    b.logos()
    assert "day" not in b.memo
    b.mono = 60
    b.logos()
    assert b.logo_calls == 1                                 # no spinning
    b.mono = 15 * 60
    b.logos_held = 4
    b.logos()
    assert b.logo_calls == 2 and b.memo["day"] == "2026-12-12"


def test_switched_off_logos_still_run_once_to_clear_the_list(monkeypatch):
    """``symbol_logos.refresh`` publishes an empty list when switched off;
    a step that never ran would leave yesterday's logos on the bus."""
    b = _Background(monkeypatch, now=ct("2026-12-12 03:00"), enabled=False)
    b.logos(), b.logos()
    assert b.logo_calls == 1


def test_a_pass_that_ends_after_midnight_marks_the_day_it_was_for(monkeypatch):
    b = _Background(monkeypatch, now=ct("2026-12-07 23:50"))
    b.inline = False
    b.case()                                                 # started Monday
    b.memo["thread"] = _Done()
    b.memo["result"] = "2026-12-07"
    b.now = ct("2026-12-08 00:10")                           # settled Tuesday
    b.inline = True
    b.case()
    assert b.memo["ran"] == "2026-12-07"
    b.now = ct("2026-12-08 16:30")
    b.case()
    assert b.case_calls == 1 and b.memo["ran"] == "2026-12-08"
