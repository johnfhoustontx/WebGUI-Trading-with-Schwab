"""The futures tiles' prior close across the 17:00 CT reopen (2026-12-10).

Measured live that evening: after the reopen Schwab's quote for every index
future already carried the NEW session's open/high/low but still the OLD
reference — /ESH27 ``closePrice`` 7330.25 (the 12-09 settle) and ``netChange``
-228.25, when the 12-10 session had closed at 7116.50. The tile read -3.04%
for a session that was down 0.13%. /ESZ26 was stale the same way, so it is not
a contract-roll effect.

The fix captures each contract's last price during the halt and, while the
quote's closePrice is still the one seen during that halt, measures the day's
change from the captured price instead.
"""
from datetime import datetime

from services.market_svc import futures_ref as fr
from shared.market_calendar import CT


def _ct(y, m, d, hh, mm=0):
    return datetime(y, m, d, hh, mm, tzinfo=CT)


def _q(last, close, chg=None, pct=None):
    q = {"lastPrice": last, "closePrice": close}
    if chg is not None:
        q["netChange"] = chg
    if pct is not None:
        q["futurePercentChange"] = pct
    return {"assetMainType": "FUTURE", "quote": q}


# ── the clock ───────────────────────────────────────────────────────────────
def test_the_daily_halt_is_16_to_17_ct():
    assert not fr.in_halt(_ct(2026, 12, 10, 15, 59))
    assert fr.in_halt(_ct(2026, 12, 10, 16, 0))
    assert fr.in_halt(_ct(2026, 12, 10, 16, 59))
    assert not fr.in_halt(_ct(2026, 12, 10, 17, 0))


def test_the_weekend_is_one_long_halt_from_friday_close_to_sunday_reopen():
    assert fr.in_halt(_ct(2026, 12, 11, 16, 30))     # Fri
    assert fr.in_halt(_ct(2026, 12, 11, 20, 0))      # Fri evening
    assert fr.in_halt(_ct(2026, 12, 12, 12, 0))      # Sat
    assert fr.in_halt(_ct(2026, 12, 13, 16, 59))     # Sun before reopen
    assert not fr.in_halt(_ct(2026, 12, 13, 17, 0))  # Sun reopen


def test_last_ended_session_after_the_reopen_is_today():
    assert str(fr.last_ended_session(_ct(2026, 12, 10, 17, 50))) == "2026-12-10"
    assert str(fr.last_ended_session(_ct(2026, 12, 10, 16, 30))) == "2026-12-10"


def test_last_ended_session_during_the_day_is_the_previous_weekday():
    assert str(fr.last_ended_session(_ct(2026, 12, 10, 10, 0))) == "2026-12-09"


def test_last_ended_session_over_a_weekend_is_friday():
    for now in (_ct(2026, 12, 12, 9), _ct(2026, 12, 13, 18), _ct(2026, 12, 14, 9)):
        assert str(fr.last_ended_session(now)) == "2026-12-11"


# ── capture ─────────────────────────────────────────────────────────────────
def test_capture_keeps_the_first_reference_seen_in_a_halt_and_the_latest_last():
    store = {}
    assert fr.capture(store, "/ESH27", _q(7116.50, 7330.25)["quote"], _ct(2026, 12, 10, 16, 1))
    # Schwab rolls its reference mid-halt: the halt's FIRST reference is the
    # one that identifies a stale quote after the reopen.
    fr.capture(store, "/ESH27", _q(7116.75, 7116.50)["quote"], _ct(2026, 12, 10, 16, 40))
    assert store["/ESH27"] == {"session": "2026-12-10", "last": 7116.75, "ref": 7330.25}


def test_capture_does_nothing_outside_the_halt():
    store = {}
    assert not fr.capture(store, "/ESH27", _q(7107.5, 7330.25)["quote"], _ct(2026, 12, 10, 17, 5))
    assert store == {}


def test_capture_refuses_a_quote_with_no_price():
    store = {}
    assert not fr.capture(store, "/ESH27", {"lastPrice": None, "closePrice": 7330.25},
                          _ct(2026, 12, 10, 16, 5))
    assert not fr.capture(store, "/ESH27", {"lastPrice": float("nan"), "closePrice": 7330.25},
                          _ct(2026, 12, 10, 16, 5))
    assert not fr.capture(store, "/ESH27", {"lastPrice": 7116.5, "closePrice": None},
                          _ct(2026, 12, 10, 16, 5))
    assert store == {}


def test_a_new_halt_replaces_the_previous_capture():
    store = {"/ESH27": {"session": "2026-12-09", "last": 7330.25, "ref": 7327.5}}
    fr.capture(store, "/ESH27", _q(7116.5, 7330.25)["quote"], _ct(2026, 12, 10, 16, 2))
    assert store["/ESH27"] == {"session": "2026-12-10", "last": 7116.5, "ref": 7330.25}


# ── the reference ───────────────────────────────────────────────────────────
_CAP = {"/ESH27": {"session": "2026-12-10", "last": 7116.50, "ref": 7330.25}}


def test_the_2026_12_10_evening_reads_minus_9_not_minus_222():
    raw = {"/ESH27": _q(7107.50, 7330.25, chg=-222.75, pct=-3.0388)}
    out, missing = fr.apply(raw, ["/ESH27"], dict(_CAP), _ct(2026, 12, 10, 17, 50))
    q = out["/ESH27"]["quote"]
    assert round(q["netChange"], 2) == -9.00
    assert round(q["futurePercentChange"], 2) == -0.13
    assert q["closePrice"] == 7116.50
    assert missing == []
    # The caller's dict is not mutated.
    assert raw["/ESH27"]["quote"]["netChange"] == -222.75


def test_once_schwab_rolls_its_reference_schwabs_numbers_stand():
    raw = {"/ESH27": _q(7107.50, 7116.50, chg=-9.0, pct=-0.1265)}
    out, _ = fr.apply(raw, ["/ESH27"], dict(_CAP), _ct(2026, 12, 11, 8, 0))
    assert out["/ESH27"]["quote"]["netChange"] == -9.0
    assert out["/ESH27"]["quote"]["closePrice"] == 7116.50


def test_during_the_halt_the_ended_sessions_own_change_stands():
    """In the halt Schwab's reference is still right for the session that just
    closed; substituting the capture there would read a flat 0.00."""
    raw = {"/ESH27": _q(7116.50, 7330.25, chg=-213.75, pct=-2.916)}
    store = {}
    out, missing = fr.apply(raw, ["/ESH27"], store, _ct(2026, 12, 10, 16, 30))
    assert out["/ESH27"]["quote"]["netChange"] == -213.75
    assert store["/ESH27"]["last"] == 7116.50
    assert missing == []


def test_a_capture_from_an_older_session_is_not_used():
    old = {"/ESH27": {"session": "2026-12-08", "last": 7327.5, "ref": 7330.25}}
    raw = {"/ESH27": _q(7107.50, 7330.25, chg=-222.75, pct=-3.0388)}
    out, missing = fr.apply(raw, ["/ESH27"], old, _ct(2026, 12, 10, 17, 50))
    assert out["/ESH27"]["quote"]["netChange"] == -222.75
    assert missing == ["/ESH27"]


def test_no_capture_falls_back_to_schwab_and_reports_it():
    raw = {"/ESH27": _q(7107.50, 7330.25, chg=-222.75, pct=-3.0388)}
    out, missing = fr.apply(raw, ["/ESH27"], {}, _ct(2026, 12, 10, 17, 50))
    assert out["/ESH27"]["quote"]["netChange"] == -222.75
    assert missing == ["/ESH27"]


def test_a_symbol_schwab_did_not_return_is_neither_adjusted_nor_reported():
    out, missing = fr.apply({}, ["/ESH27"], dict(_CAP), _ct(2026, 12, 10, 17, 50))
    assert out == {} and missing == []


def test_sunday_reopen_measures_from_fridays_close():
    store = {}
    # Fri 12-11: the session closes at 7150.00; Schwab still shows Thursday's 7116.50.
    fr.apply({"/ESH27": _q(7150.0, 7116.50)}, ["/ESH27"], store, _ct(2026, 12, 11, 16, 5))
    # Saturday polls keep the same capture.
    fr.apply({"/ESH27": _q(7150.0, 7116.50)}, ["/ESH27"], store, _ct(2026, 12, 12, 10, 0))
    assert store["/ESH27"] == {"session": "2026-12-11", "last": 7150.0, "ref": 7116.50}
    # Sun 17:30: Schwab's reference has not rolled.
    raw = {"/ESH27": _q(7135.0, 7116.50, chg=18.5, pct=0.26)}
    out, _ = fr.apply(raw, ["/ESH27"], store, _ct(2026, 12, 13, 17, 30))
    q = out["/ESH27"]["quote"]
    assert round(q["netChange"], 2) == -15.00
    assert round(q["futurePercentChange"], 2) == -0.21
    # And on Monday morning, still unrolled, the same answer.
    out, _ = fr.apply(raw, ["/ESH27"], store, _ct(2026, 12, 14, 9, 0))
    assert round(out["/ESH27"]["quote"]["netChange"], 2) == -15.00


def test_a_flat_session_reads_zero_from_the_capture_not_the_stale_close():
    """normalize_quote falls back to closePrice when the percent is 0.0, so the
    stale closePrice must be replaced too or a flat tape reads -3%."""
    from services.market_svc import classify
    raw = {"/ESH27": _q(7116.50, 7330.25, chg=-213.75, pct=-2.916)}
    out, _ = fr.apply(raw, ["/ESH27"], dict(_CAP), _ct(2026, 12, 10, 18, 0))
    assert classify.normalize_quote(out["/ESH27"]) == (7116.50, 0.0, 0.0)


# ── the wiring in compute (Redis-backed, reported once) ─────────────────────
def _entries():
    from services.market_svc import symbols
    from datetime import date
    return symbols.symbol_map(date(2026, 12, 10))


def test_correct_futures_survives_a_restart_after_the_reopen():
    from shared.bus import Bus
    from services.market_svc import compute
    bus = Bus(fake=True)
    entries = _entries()
    es = next(e["quote_symbol"] for e in entries if e.get("future_root") == "/ES")
    assert es == "/ESH27"
    compute.correct_futures(bus, {es: _q(7116.50, 7330.25)}, entries,
                            now=_ct(2026, 12, 10, 16, 10))
    compute.reset_futures_ref()            # the service restarts at 17:20
    out = compute.correct_futures(bus, {es: _q(7107.50, 7330.25, chg=-222.75, pct=-3.04)},
                                  entries, now=_ct(2026, 12, 10, 17, 20))
    assert round(out[es]["quote"]["netChange"], 2) == -9.00


def test_the_tile_reads_minus_0_13_percent():
    from shared.bus import Bus
    from services.market_svc import compute
    bus = Bus(fake=True)
    entries = _entries()
    compute.correct_futures(bus, {"/ESH27": _q(7116.50, 7330.25)}, entries,
                            now=_ct(2026, 12, 10, 16, 10))
    raw = compute.correct_futures(
        bus, {"/ESH27": _q(7107.50, 7330.25, chg=-222.75, pct=-3.0388)}, entries,
        now=_ct(2026, 12, 10, 17, 50))
    d = compute.build_dashboard(raw, sector_pcr=None, proxy_up=True, entries=entries,
                                charts_cfg={"enabled": False})
    tile = next(t for c in d["categories"] for t in c["tiles"] if t["display"] == "/ES[H27]")
    assert round(tile["change"], 2) == -9.00
    assert round(tile["change_pct"], 2) == -0.13


def test_an_uncorrected_contract_is_reported_once_per_session(monkeypatch):
    from shared.bus import Bus
    from services.market_svc import compute
    calls = []
    monkeypatch.setattr(compute._degrade, "degraded",
                        lambda area, **kw: calls.append((area, kw.get("detail"))))
    bus = Bus(fake=True)
    raw = {"/ESH27": _q(7107.50, 7330.25, chg=-222.75, pct=-3.04)}
    for minute in (20, 21, 22):
        out = compute.correct_futures(bus, raw, _entries(), now=_ct(2026, 12, 10, 17, minute))
        assert out["/ESH27"]["quote"]["netChange"] == -222.75
    assert [a for a, _ in calls] == ["market.futures_prior_close"]
    assert "/ESH27" in calls[0][1]
