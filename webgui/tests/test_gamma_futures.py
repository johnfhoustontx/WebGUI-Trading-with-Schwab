"""Dealer Positioning with /ES and /NQ: the dropdown order, the band note, the
panels a future does not have, the overnight session on one axis, the help text
and the Options Matrix's blank cells for a future's missing readings."""
import datetime as dt

from pages.options import gamma, gamma_futures, matrix


def _ct(y, m, d, h, mi):
    from zoneinfo import ZoneInfo
    return dt.datetime(y, m, d, h, mi, tzinfo=ZoneInfo("America/Chicago"))


def test_futures_symbol_in_dropdown_order():
    cached = {"symbols": ["$SPX", "/ES", "SPY", "$NDX", "/NQ", "QQQ"]}
    assert gamma.symbol_options(cached) == ["$SPX", "/ES", "SPY", "$NDX", "/NQ", "QQQ"]


def test_band_note_from_payload():
    snap = {"symbol": "/ES", "banded_pct": 5, "futures_session": "2026-12-18"}
    note = gamma_futures.band_note(snap, now=_ct(2026, 12, 18, 10, 0))
    assert note == "Futures options, strikes within 5% of the price"
    # The number is the payload's, never a literal.
    snap["banded_pct"] = 3.5
    assert "3.5%" in gamma_futures.band_note(snap, now=_ct(2026, 12, 18, 10, 0))


def test_band_note_names_a_session_that_is_not_today():
    snap = {"symbol": "/ES", "banded_pct": 5, "futures_session": "2026-12-18"}
    note = gamma_futures.band_note(snap, now=_ct(2026, 12, 20, 12, 0))   # Saturday
    assert "session of 2026-12-18" in note


def test_band_note_evening_shows_no_date_for_tonights_session():
    # 18:00 CT Thursday: the session in force is Friday's, and it is the one shown.
    snap = {"symbol": "/ES", "banded_pct": 5, "futures_session": "2026-12-18"}
    assert "session of" not in gamma_futures.band_note(snap, now=_ct(2026, 12, 17, 18, 0))


def test_band_note_blank_for_an_equity():
    assert gamma_futures.band_note({"symbol": "SPY", "banded_pct": 5}) == ""
    assert gamma_futures.band_note(None) == ""


def test_no_flow_panels_for_futures():
    snap = {"symbol": "/NQ", "banded_pct": 5, "flow": None, "prem_ladder": None}
    for view in ("Flow", "Open Interest", "Term"):
        assert gamma_futures.hides_view(snap, view)
        assert "futures" in gamma_futures.unavailable_text(snap, view).lower()
    for view in ("GEX", "Charm", "DEX", "Vanna"):
        assert not gamma_futures.hides_view(snap, view)
    assert not gamma_futures.hides_view({"symbol": "SPY"}, "Flow")
    assert not gamma_futures.hides_view(None, "Flow")


def test_overnight_axis_spans_session():
    # 18:00 -> 15:59 the next day: one session, one column a minute, no cut at
    # the equity day's edges, and every label distinct.
    start = dt.datetime(2026, 12, 17, 17, 0).timestamp()
    rows = [(int(start + 60 * i), 6000.0, None, None, None, 0.0,
             {6000.0: {"call": 1.0, "put": -1.0, "net": 0.0}})
            for i in range(23 * 60)]          # 17:00 ... 15:59 the next day
    cats = gamma.heatmap_categories(rows)
    assert len(cats) == len(rows)
    assert len(set(cats)) == len(cats)
    assert cats[0] == "17:00" and cats[-1] == "15:59"


def test_page_help_mentions_futures():
    import page_help
    text = page_help.help_md("/options/gamma")
    assert "/ES" in text and "futures" in text.lower()


def test_matrix_blank_cells_for_a_future():
    payload = {"rows": [{
        "symbol": "/ES", "spot": 6000.0, "day_pct": None, "trend_state": "flat",
        "call_accel": None, "put_accel": None, "pc_ratio": None,
        "net_prem_m": None, "gex_regime": "na", "n_signals": None,
        "n_alerts": None, "signal": None, "hotness": None}]}
    r = matrix.matrix_rows(payload)[0]
    for field in ("n_signals", "n_alerts", "pc_ratio", "net_prem_m", "hotness"):
        assert r[field] is None          # a null cell prints blank or a dash, never "None"
    assert "None" not in str(r["signal_label"])


def test_matrix_rows_sort_with_missing_counts():
    from pages import ui_kit
    rows = matrix.matrix_rows({"rows": [
        {"symbol": "SPY", "n_signals": 3, "n_alerts": 2, "hotness": 4},
        {"symbol": "/ES", "n_signals": None, "n_alerts": None, "hotness": None}]})
    ordered = sorted(rows, key=lambda r: ui_kit.sort_value(r["n_signals"]))
    assert [r["symbol"] for r in ordered] == ["/ES", "SPY"]
