"""The Symbol Snapshot's stored figures: profile, financials, performance."""
from services.trade_svc import symbol_profile_store as store


def _conn(tmp_path):
    return store.init_db(tmp_path / "profile.db")


def test_profile_round_trip(tmp_path):
    conn = _conn(tmp_path)
    store.put_profile(conn, "TSLA", {"name": "Tesla, Inc.", "pe": 397.5,
                                     "beta": None, "kind": "stock"}, "2026-12-28")
    got = store.get(conn, "TSLA")
    assert got["symbol"] == "TSLA"
    assert got["profile"]["name"] == "Tesla, Inc."
    assert got["profile"]["pe"] == 397.5
    assert got["profile"]["beta"] is None
    assert got["profile_day"] == "2026-12-28"


def test_a_profile_is_replaced_not_merged(tmp_path):
    conn = _conn(tmp_path)
    store.put_profile(conn, "TSLA", {"pe": 1.0, "beta": 2.0}, "2026-12-28")
    store.put_profile(conn, "TSLA", {"pe": 3.0}, "2026-12-29")
    got = store.get(conn, "TSLA")
    assert got["profile"] == {"pe": 3.0}
    assert got["profile_day"] == "2026-12-29"


def test_financials_round_trip_keeps_order_and_none(tmp_path):
    conn = _conn(tmp_path)
    rows = [{"period": "2024", "revenue": 97.69e9, "net_income": 7.1e9,
             "fcf": 3.6e9, "cash": 36.6e9, "debt": None},
            {"period": "TTM", "revenue": 103.57e9, "net_income": None,
             "fcf": None, "cash": None, "debt": None}]
    store.put_financials(conn, "TSLA", rows, "2026-12-28")
    got = store.get(conn, "TSLA")
    assert got["financials"] == rows
    assert got["financials"][0]["debt"] is None
    assert got["financials_day"] == "2026-12-28"
    assert store.financials_day(conn, "TSLA") == "2026-12-28"


def test_financials_are_replaced_not_appended(tmp_path):
    conn = _conn(tmp_path)
    one = {"period": "2023", "revenue": 1.0, "net_income": 1.0, "fcf": 1.0,
           "cash": 1.0, "debt": 1.0}
    store.put_financials(conn, "TSLA", [one, dict(one, period="2024")], "2026-12-01")
    store.put_financials(conn, "TSLA", [dict(one, period="2025")], "2026-12-28")
    assert [r["period"] for r in store.get(conn, "TSLA")["financials"]] == ["2025"]


def test_an_empty_financials_pull_still_records_its_day(tmp_path):
    """A fund has no filings: the day is kept so it is not refetched daily."""
    conn = _conn(tmp_path)
    store.put_financials(conn, "SPY", [], "2026-12-28")
    assert store.financials_day(conn, "SPY") == "2026-12-28"
    assert store.financials_day(conn, "QQQ") is None


def test_performance_round_trip(tmp_path):
    conn = _conn(tmp_path)
    store.put_performance(conn, "SPY", [{"days": 252, "pct": 18.2},
                                        {"days": 21, "pct": None}], "2026-12-28")
    assert store.get(conn, "SPY")["performance"] == [
        {"days": 21, "pct": None}, {"days": 252, "pct": 18.2}]


def test_an_unknown_symbol_is_none(tmp_path):
    assert store.get(_conn(tmp_path), "NOPE") is None


def test_init_twice_keeps_the_rows(tmp_path):
    conn = _conn(tmp_path)
    store.put_profile(conn, "TSLA", {"pe": 1.0}, "2026-12-28")
    store.close_db(conn)
    assert store.get(_conn(tmp_path), "TSLA")["profile"] == {"pe": 1.0}


def test_last_run_day(tmp_path):
    conn = _conn(tmp_path)
    assert store.last_run_day(conn) is None
    store.set_last_run_day(conn, "2026-12-28")
    assert store.last_run_day(conn) == "2026-12-28"


def test_the_default_path_is_resolved_at_call_time(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DEFAULT_DB_PATH", tmp_path / "late.db")
    store.close_db(store.init_db())
    assert (tmp_path / "late.db").exists()


# ── the nightly case ────────────────────────────────────────────────────────

CASE = {"bull": ["a", "b", "c"], "bear": ["d", "e", "f"],
        "verdict": "bull", "reason": "Calls lead."}


def test_a_case_round_trips_without_the_facts_it_was_given(tmp_path):
    conn = _conn(tmp_path)
    store.put_case(conn, "TSLA", "2026-12-28", CASE, ["Price is $393.52."])
    got = store.get(conn, "TSLA")
    assert got["case"] == {"day": "2026-12-28", **CASE}
    assert "facts" not in got["case"]
    assert store.case_facts(conn, "TSLA", "2026-12-28") == ["Price is $393.52."]


def test_the_newest_case_is_the_one_read_and_older_ones_are_kept(tmp_path):
    conn = _conn(tmp_path)
    store.put_case(conn, "TSLA", "2026-12-28", CASE, [])
    store.put_case(conn, "TSLA", "2026-12-29", {**CASE, "verdict": "bear"}, [])
    assert store.get(conn, "TSLA")["case"]["day"] == "2026-12-29"
    assert store.get(conn, "TSLA")["case"]["verdict"] == "bear"
    assert store.case_facts(conn, "TSLA", "2026-12-28") == []
    assert store.case_day(conn, "TSLA") == "2026-12-29"


def test_a_symbol_with_no_case_reads_none(tmp_path):
    conn = _conn(tmp_path)
    store.put_profile(conn, "TSLA", {"pe": 1.0}, "2026-12-28")
    assert store.get(conn, "TSLA")["case"] is None
    assert store.case_day(conn, "TSLA") is None


def test_the_case_run_day_is_kept_apart_from_the_refresh_day(tmp_path):
    conn = _conn(tmp_path)
    store.set_last_run_day(conn, "2026-12-28")
    assert store.last_case_day(conn) is None
    store.set_last_case_day(conn, "2026-12-28")
    assert store.last_case_day(conn) == "2026-12-28"
    assert store.last_run_day(conn) == "2026-12-28"
