"""Revenue, net income, cash and debt out of SEC company facts."""
import json

from services.trade_svc import edgar_financials as ef

REV = "RevenueFromContractWithCustomerExcludingAssessedTax"


def _year(year, val, filed=None, form="10-K"):
    return {"start": f"{year}-01-01", "end": f"{year}-12-31", "val": val,
            "form": form, "filed": filed or f"{year + 1}-02-01"}


def _span(start, end, val, filed="2026-11-01"):
    return {"start": start, "end": end, "val": val, "form": "10-Q", "filed": filed}


def _at(end, val, filed=None):
    return {"end": end, "val": val, "form": "10-K", "filed": filed or end}


def _body(**concepts):
    return json.dumps({"facts": {"us-gaap": {
        name: {"units": {"USD": rows}} for name, rows in concepts.items()}}})


def _full():
    return _body(**{
        REV: [_year(y, v) for y, v in
              ((2020, 31.5e9), (2021, 53.8e9), (2022, 81.5e9), (2023, 96.8e9),
               (2024, 97.7e9), (2025, 94.8e9))],
        "NetIncomeLoss": [_year(y, v) for y, v in
                          ((2021, 5.5e9), (2022, 12.6e9), (2023, 15.0e9),
                           (2024, 7.1e9), (2025, 3.8e9))],
        "NetCashProvidedByUsedInOperatingActivities": [_year(2025, 14.0e9)],
        "PaymentsToAcquirePropertyPlantAndEquipment": [_year(2025, 10.0e9)],
        "CashAndCashEquivalentsAtCarryingValue": [
            _at("2024-12-31", 16.1e9), _at("2025-12-31", 20.0e9)],
        "LongTermDebtNoncurrent": [_at("2025-12-31", 5.0e9)],
        "LongTermDebtCurrent": [_at("2025-12-31", 2.0e9)],
    })


def test_annual_rows_oldest_first_and_capped():
    rows = ef.parse_financials(_full(), years=5)
    assert [r["period"] for r in rows] == ["2021", "2022", "2023", "2024", "2025"]
    assert rows[0]["revenue"] == 53.8e9
    assert rows[-1] == {"period": "2025", "revenue": 94.8e9, "net_income": 3.8e9,
                        "fcf": 4.0e9, "cash": 20.0e9, "debt": 7.0e9}


def test_a_missing_figure_is_none_and_the_rest_still_store():
    rows = ef.parse_financials(_full(), years=5)
    by = {r["period"]: r for r in rows}
    assert by["2024"]["debt"] is None          # no debt tag at that year end
    assert by["2024"]["cash"] == 16.1e9
    assert by["2024"]["fcf"] is None
    assert by["2023"]["cash"] is None


def test_revenue_comes_from_a_later_tag_when_the_first_is_absent():
    rows = ef.parse_financials(_body(Revenues=[_year(2025, 9.0e9)]), years=5)
    assert rows == [{"period": "2025", "revenue": 9.0e9, "net_income": None,
                     "fcf": None, "cash": None, "debt": None}]


def test_a_restated_period_takes_the_newest_filing():
    body = _body(**{REV: [_year(2024, 1.0, filed="2025-02-01"),
                          _year(2024, 2.0, filed="2026-02-01")]})
    assert ef.parse_financials(body, years=5)[0]["revenue"] == 2.0


def test_debt_falls_back_to_the_single_long_term_tag():
    body = _body(**{REV: [_year(2025, 1.0)],
                    "LongTermDebt": [_at("2025-12-31", 3.0e9)]})
    assert ef.parse_financials(body, years=5)[0]["debt"] == 3.0e9


def test_a_quarter_is_not_read_as_a_year():
    body = _body(**{REV: [_span("2025-01-01", "2025-03-31", 5.0)]})
    assert ef.parse_financials(body, years=5) == []


def test_trailing_twelve_months_is_year_plus_this_year_to_date_less_last():
    body = _body(**{
        REV: [_year(2025, 100.0),
              _span("2025-01-01", "2025-09-30", 70.0, filed="2025-10-20"),
              _span("2026-01-01", "2026-09-30", 80.0)],
        "NetIncomeLoss": [_year(2025, 10.0),
                          _span("2025-01-01", "2025-09-30", 6.0, filed="2025-10-20"),
                          _span("2026-01-01", "2026-09-30", 9.0)],
        "CashAndCashEquivalentsAtCarryingValue": [_at("2026-09-30", 44.0)],
    })
    rows = ef.parse_financials(body, years=5)
    assert rows[-1] == {"period": "TTM", "revenue": 110.0, "net_income": 13.0,
                        "fcf": None, "cash": 44.0, "debt": None}


def test_no_trailing_row_without_a_year_to_date_after_the_last_year():
    rows = ef.parse_financials(_full(), years=5)
    assert all(r["period"] != "TTM" for r in rows)


def test_no_trailing_row_when_last_years_matching_period_is_missing():
    body = _body(**{REV: [_year(2025, 100.0),
                          _span("2026-01-01", "2026-09-30", 80.0)]})
    assert [r["period"] for r in ef.parse_financials(body, years=5)] == ["2025"]


def test_garbage_is_an_empty_list():
    assert ef.parse_financials("not json", years=5) == []
    assert ef.parse_financials("[]", years=5) == []
    assert ef.parse_financials(json.dumps({"facts": None}), years=5) == []


def test_fetch_is_none_without_a_cik(monkeypatch):
    monkeypatch.setattr(ef.edgar, "_ticker_map", lambda conn: {"AAPL": "0000320193"})
    assert ef.fetch(object(), "SPY", years=5) is None


def test_fetch_is_none_on_a_transport_failure(monkeypatch):
    monkeypatch.setattr(ef.edgar, "_ticker_map", lambda conn: {"TSLA": "0001318605"})

    def boom(cik):
        raise OSError("503")
    monkeypatch.setattr(ef.edgar, "_fetch_facts", boom)
    assert ef.fetch(object(), "TSLA", years=5) is None


def test_fetch_parses_the_facts(monkeypatch):
    monkeypatch.setattr(ef.edgar, "_ticker_map", lambda conn: {"TSLA": "0001318605"})
    monkeypatch.setattr(ef.edgar, "_fetch_facts", lambda cik: _full())
    assert [r["period"] for r in ef.fetch(object(), "tsla", years=2)] == ["2024", "2025"]


def _fy(start, end, val):
    return {"start": start, "end": end, "val": val, "form": "10-K", "filed": end}


def test_a_52_week_year_ending_in_early_january_is_the_year_it_covered():
    """A 52/53-week filer: one year ends 2022-01-01, the next 2022-12-31. Both
    end in calendar 2022, and two rows named 2022 broke the store on prod."""
    rows = ef.parse_financials(_body(**{REV: [
        _fy("2020-01-05", "2021-01-02", 1.0), _fy("2021-01-03", "2022-01-01", 2.0),
        _fy("2022-01-02", "2022-12-31", 3.0), _fy("2023-01-01", "2023-12-30", 4.0)]}), 5)
    assert [(r["period"], r["revenue"]) for r in rows] == [
        ("2020", 1.0), ("2021", 2.0), ("2022", 3.0), ("2023", 4.0)]


def test_two_years_that_still_share_a_name_keep_the_newer_one():
    """A changed fiscal year end: a stub year and a full year inside one
    calendar year. A period is named once, whatever the filings say."""
    rows = ef.parse_financials(_body(**{REV: [
        _fy("2023-07-01", "2024-06-30", 5.0), _fy("2024-01-01", "2024-12-31", 6.0),
        _fy("2025-01-01", "2025-12-31", 7.0)]}), 5)
    periods = [r["period"] for r in rows]
    assert periods == ["2024", "2025"] and len(set(periods)) == len(periods)
    assert rows[0]["revenue"] == 6.0


def test_a_trailing_twelve_months_from_a_quarterly_report_is_not_a_year():
    """Seen on prod (AMZN): a 10-Q reports net income for the twelve months to
    the quarter's end. It spans a year, but it is not a fiscal year: it became
    a row named for a year that has not ended, with no revenue."""
    ttm = {"start": "2025-10-01", "end": "2026-09-30", "val": 9.0,
           "form": "10-Q", "filed": "2026-10-30"}
    rows = ef.parse_financials(_body(**{
        REV: [_year(2024, 1.0), _year(2025, 2.0)],
        "NetIncomeLoss": [_year(2024, 0.1), _year(2025, 0.2), ttm]}), 5)
    assert [r["period"] for r in rows] == ["2024", "2025"]
    assert rows[-1]["net_income"] == 0.2
