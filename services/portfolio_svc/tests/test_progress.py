"""Trade progress: where a trade's mark stands between its opening price, its
target and its stop, as one of a fixed set of verdicts."""
import pytest

from services.portfolio_svc import progress as pg
from services.portfolio_svc import stop_alerts as sa
from shared import portfolio_config

_SETTINGS = {"enabled": True, "near_target_pct": 80.0, "flat_pct": 10.0,
             "at_risk_pct": 50.0, "late_dte": 2,
             "rescue": {"enabled": True, "verdicts": ["At risk"]},
             "review": {"enabled": True}}
_TOS = {"stop_type": "fixed",
        "credit": {"stop_pct": 100.0, "trail_pct": 100.0, "target_pct": 50.0},
        "debit": {"stop_pct": 50.0, "trail_pct": 50.0, "target_pct": 70.0}}
_DAY = "2026-12-01"


def _credit(mark, expiry="2026-12-18"):
    """Sold for 1.00: target 0.50, stop 2.00."""
    return {"side": "credit", "entry": 1.00, "mark": mark, "expiry": expiry}


def _debit(mark, expiry="2026-12-18"):
    """Bought for 2.00: target 3.40, stop 1.00."""
    return {"side": "debit", "entry": 2.00, "mark": mark, "expiry": expiry}


def _read(trade, stop=None, target=None, day=_DAY, settings=_SETTINGS):
    credit = trade["side"] == "credit"
    stop = stop if stop is not None else (2.00 if credit else 1.00)
    target = target if target is not None else pg.target_level(
        trade["side"], trade["entry"], _TOS)
    return pg.read(trade, stop, "computed fixed stop", target, day, settings)


def test_the_target_is_below_a_credit_and_above_a_debit():
    assert pg.target_level("credit", 1.00, _TOS) == pytest.approx(0.50)
    assert pg.target_level("debit", 2.00, _TOS) == pytest.approx(3.40)


@pytest.mark.parametrize("mark, verdict", [
    (0.50, "Target reached"), (0.40, "Target reached"),
    (0.60, "Near target"),                  # 80% of the way
    (0.61, "On track"), (0.94, "On track"),
    (0.96, "Little change"), (1.00, "Little change"), (1.09, "Little change"),
    (1.10, "Behind"), (1.49, "Behind"),
    (1.50, "At risk"), (1.99, "At risk"),
    (2.00, "Past its stop"), (3.00, "Past its stop"),
    (None, "No price"),
])
def test_a_credit_trades_verdicts(mark, verdict):
    got = _read(_credit(mark))
    assert got["verdict"] == verdict
    assert got["tone"] == pg.VERDICTS[verdict]


@pytest.mark.parametrize("mark, verdict", [
    (3.40, "Target reached"), (3.20, "Near target"), (2.50, "On track"),
    (2.05, "Little change"), (1.95, "Little change"),
    (1.80, "Behind"), (1.40, "At risk"), (1.00, "Past its stop"), (0.50, "Past its stop"),
])
def test_a_debit_trades_verdicts(mark, verdict):
    assert _read(_debit(mark))["verdict"] == verdict


def test_the_sentence_names_the_prices_the_stop_and_the_time_left():
    got = _read(_credit(0.75))
    assert got["detail"] == ("Now 0.75 to buy back, opened at 1.00: 50% of the way to "
                             "the 0.50 target. Stop 2.00 (computed fixed stop). 17 days left.")
    assert _read(_debit(1.80))["detail"].startswith(
        "Now 1.80 to sell, opened at 2.00: 20% of the way to the stop.")
    assert _read(_credit(0.75, expiry=_DAY))["detail"].endswith("Expires today.")
    assert _read(_credit(0.75, expiry="2026-12-02"))["detail"].endswith("1 day left.")
    assert _read(_credit(0.75, expiry="soon"))["detail"].endswith("(computed fixed stop).")


def test_a_losing_trade_with_little_time_left_is_at_risk():
    assert _read(_credit(1.20))["verdict"] == "Behind"
    late = _read(_credit(1.20, expiry="2026-12-03"))
    assert late["verdict"] == "At risk" and "little time left" in late["detail"]
    # Even one that has hardly moved, but never a winning one.
    assert _read(_credit(1.05, expiry="2026-12-03"))["verdict"] == "At risk"
    assert _read(_credit(0.80, expiry="2026-12-03"))["verdict"] == "On track"


def test_a_stop_moved_into_profit_is_still_a_stop():
    # Sold for 1.00, the stop order since moved down to 0.80.
    assert _read(_credit(0.70), stop=0.80)["verdict"] == "On track"
    assert _read(_credit(0.85), stop=0.80)["verdict"] == "Past its stop"


def test_the_thresholds_are_read_from_the_settings():
    loose = {**_SETTINGS, "near_target_pct": 40.0, "at_risk_pct": 20.0, "flat_pct": 0.0}
    assert _read(_credit(0.75), settings=loose)["verdict"] == "Near target"
    assert _read(_credit(1.20), settings=loose)["verdict"] == "At risk"
    assert _read(_credit(0.99), settings=loose)["verdict"] == "On track"


# ── the rows ─────────────────────────────────────────────────────────────────

def _leg(strike, qty, avg, mark):
    return {"symbol": f"SPY   261218P{int(strike * 1000):08d}", "underlying": "SPY",
            "asset_type": "OPTION", "quantity": qty, "avg_price": avg,
            "market_value": qty * mark * 100}


def _spread(cost):
    """A 600/595 put credit spread opened for 1.00, now ``cost`` to buy back."""
    return [_leg(600, -2, 2.50, cost + 1.0), _leg(595, 2, 1.50, 1.0)]


class _Monitor:
    def __init__(self, answer, exits=None):
        self.answer, self.asked, self.sold = answer, [], False
        self.exits = exits

    def exits_of(self, trade, settings):
        return self.exits

    def ended(self, trade):
        return self.sold

    def stop_of(self, trade, settings):
        self.asked.append(trade["key"])
        return self.answer


@pytest.fixture
def config(monkeypatch):
    live = dict(_SETTINGS)
    monkeypatch.setattr(portfolio_config, "progress", lambda: live)
    monkeypatch.setattr(pg.tos_order_config, "settings", lambda: _TOS)
    monkeypatch.setattr(portfolio_config, "rescue", lambda: live["rescue"])
    monkeypatch.setattr(portfolio_config, "review", lambda: live["review"])
    return live


def _payload(model):
    return {"account_groups": [{"account": a["label"]} for a in model["accounts"]]}


def test_attach_gives_each_account_its_rows_from_the_monitors_stop(config):
    model = {"accounts": [{"label": "Trading", "positions": _spread(1.30)},
                          {"label": "Roth IRA", "positions": []}]}
    payload = _payload(model)
    order = {"kind": "order", "source": "schwab", "price": 1.50}
    monitor = _Monitor((1.50, order))
    pg.attach(payload, model, today=_DAY, monitor=monitor)
    (row,) = payload["account_groups"][0]["progress_rows"]
    assert row["row_id"] == "a0:progress:0"
    assert row["trade"] == "SPY Put Credit Spread 600.00/595.00 · 2026-12-18"
    # 1.30 against the order's 1.50: 60% of the way, where the computed 2.00 is 30%.
    assert (row["verdict"], row["verdict_tone"]) == ("At risk", "neg")
    assert "Stop 1.50 (your working stop at Schwab)" in row["detail"]
    assert payload["account_groups"][1]["progress_rows"] == []     # the IRA is shown too
    assert len(monitor.asked) == 1


def test_attach_puts_each_trades_progress_on_its_own_options_row(config):
    """The page's Progress column: the i-th option group is row ``a<n>:opt:<i>``,
    and a group that is not a watched trade (here: expired) keeps its own cells."""
    old = {"symbol": "AAPL  261120C00200000", "underlying": "AAPL",
           "asset_type": "OPTION", "quantity": 1, "avg_price": 1.0, "market_value": 0.0}
    model = {"accounts": [{"label": "Trading", "positions": [old] + _spread(1.30)}]}
    payload = _payload(model)
    payload["account_groups"][0]["option_rows"] = [
        {"row_id": "a0:opt:0", "verdict": "—"}, {"row_id": "a0:opt:1", "verdict": "—"}]
    pg.attach(payload, model, today=_DAY, monitor=_Monitor(None))
    expired, spread = payload["account_groups"][0]["option_rows"]
    assert expired == {"row_id": "a0:opt:0", "verdict": "—"}
    assert (spread["verdict"], spread["verdict_tone"]) == ("Behind", "warn")
    assert "Stop 2.00 (computed fixed stop)" in spread["verdict_detail"]
    assert len(payload["account_groups"][0]["progress_rows"]) == 1


def _rescue_row(config, cost):
    model = {"accounts": [{"label": "Trading", "positions": _spread(cost)}]}
    payload = _payload(model)
    payload["account_groups"][0]["option_rows"] = [{"row_id": "a0:opt:0"}]
    pg.attach(payload, model, today=_DAY, monitor=_Monitor(None))
    return payload["account_groups"][0]["option_rows"][0]


def test_an_at_risk_trade_carries_what_its_rescue_button_sends(config):
    row = _rescue_row(config, 1.60)              # 60% of the way to the 2.00 stop
    assert row["verdict"] == "At risk"
    assert row["rescue_spec"] == {
        "symbol": "SPY", "strategy": "PCS", "short_strike": 600.0,
        "long_strike": 595.0, "expiration": "2026-12-18", "quantity": 2,
        "entry_credit": pytest.approx(1.00)}
    assert row["rescue_title"] == "SPY Put Credit Spread 600.00 / 595.00 · 2026-12-18"


def test_only_the_configured_verdicts_get_a_rescue_button(config):
    behind = _rescue_row(config, 1.30)
    assert behind["verdict"] == "Behind" and "rescue_spec" not in behind
    config["rescue"] = {"enabled": True, "verdicts": ["Behind"]}
    assert "rescue_spec" in _rescue_row(config, 1.30)
    assert "rescue_spec" not in _rescue_row(config, 1.60)
    config["rescue"] = {"enabled": False, "verdicts": ["At risk"]}
    assert "rescue_spec" not in _rescue_row(config, 1.60)


def test_a_readable_trade_carries_its_three_chances(config, monkeypatch):
    seen = []

    def get(trade, qtys, spot, stop, target, now, settings):
        seen.append((qtys, spot, stop, target))
        return {"assign": 41, "stop": 58, "target": 30}
    monkeypatch.setattr(pg.chances.READER, "get", get)
    row = _rescue_row(config, 1.30)
    assert row["chances"] == {"assign": 41, "stop": 58, "target": 30}
    assert row["chance_top"] == "stop"
    # the levels Progress is judged against; no stock price was streamed
    assert seen == [([1, 1], None, pytest.approx(2.00), pytest.approx(0.50))]
    monkeypatch.setattr(pg.chances.READER, "get", lambda *a: None)
    assert "chances" not in _rescue_row(config, 1.30)


def test_a_fault_in_the_chances_leaves_the_rest_of_the_row(config, monkeypatch):
    def boom(*a):
        raise RuntimeError("x")
    counted = []
    monkeypatch.setattr(pg.chances.READER, "get", boom)
    monkeypatch.setattr(pg._degrade, "degraded", lambda area, **k: counted.append(area))
    row = _rescue_row(config, 1.60)
    assert "chances" not in row and row["rescue_spec"] and row["review_spec"]
    assert counted == ["portfolio.chances"]


def test_every_readable_trade_carries_what_its_review_button_sends(config):
    """Review is on every verdict, not only the Rescue ones, and carries the
    trade's own Progress so the review can read it."""
    behind = _rescue_row(config, 1.30)
    assert behind["verdict"] == "Behind" and "rescue_spec" not in behind
    spec = behind["review_spec"]
    assert spec["strategy"] == "PCS" and spec["quantity"] == 2
    assert spec["title"] == "SPY Put Credit Spread 600.00 / 595.00 · 2026-12-18"
    assert spec["verdict"] == "Behind"
    assert "Stop 2.00" in spec["verdict_detail"]
    assert "review_spec" in _rescue_row(config, 0.80)          # a winner too
    config["review"] = {"enabled": False}
    assert "review_spec" not in _rescue_row(config, 1.30)


def test_a_trade_the_engine_cannot_read_gets_no_review():
    row = {"verdict": "On track", "verdict_detail": "Now 0.80."}
    assert pg.review_cells({"kind": "single"}, row, {"enabled": True}) == {}


def test_the_hover_text_is_where_it_stands_then_what_is_coming_up():
    row = {"verdict": "Behind", "verdict_tone": "warn", "detail": "Now 1.30.",
           "coming": "Earnings Tue.", "coming_tone": "warn"}
    assert pg.option_cells(row)["verdict_detail"] == "Now 1.30.\nEarnings Tue."
    assert pg.option_cells(dict(row, coming="–"))["verdict_detail"] == "Now 1.30."


def test_the_amber_mark_carries_only_the_warnings_as_its_hover_text():
    row = {"verdict": "Behind", "verdict_tone": "warn", "detail": "Now 1.30.",
           "coming": "Earnings Tue. Dividend date not known.", "coming_tone": "warn",
           "coming_warn": "Earnings Tue."}
    assert pg.option_cells(row)["coming_warn"] == "Earnings Tue."
    del row["coming_warn"]
    assert pg.option_cells(row)["coming_warn"] == ""


def test_a_trade_the_monitor_has_no_stop_for_is_read_against_the_computed_one(config):
    model = {"accounts": [{"label": "Trading", "positions": _spread(1.30)}]}
    payload = _payload(model)
    pg.attach(payload, model, today=_DAY, monitor=_Monitor(None))
    (row,) = payload["account_groups"][0]["progress_rows"]
    assert row["verdict"] == "Behind"
    assert "Stop 2.00 (computed fixed stop)" in row["detail"]


def test_attach_adds_nothing_when_off_or_with_no_per_account_model(config):
    model = {"accounts": [{"label": "Trading", "positions": _spread(1.30)}]}
    merged = {"account_groups": [{"account": "All accounts"}]}
    pg.attach(merged, {"holdings": []}, today=_DAY, monitor=_Monitor(None))
    assert "progress_rows" not in merged["account_groups"][0]
    config["enabled"] = False
    payload = _payload(model)
    pg.attach(payload, model, today=_DAY, monitor=_Monitor(None))
    assert "progress_rows" not in payload["account_groups"][0]
    config["enabled"] = True                                       # the partner
    pg.attach(payload, model, today=_DAY, monitor=_Monitor(None))
    assert len(payload["account_groups"][0]["progress_rows"]) == 1


def test_attach_never_raises(config):
    payload = {"account_groups": [{"account": "Trading"}]}
    pg.attach(payload, {"accounts": ["not an account"]}, today=_DAY, monitor=_Monitor(None))
    assert "progress_rows" not in payload["account_groups"][0]


# ── the monitor's side of it ─────────────────────────────────────────────────

def test_the_monitor_answers_with_the_stop_its_notices_use(tmp_path, monkeypatch):
    monkeypatch.setattr(sa.tos_order_config, "settings", lambda: _TOS)
    trade = sa.watched_trades([{"label": "Trading", "positions": _spread(1.30)}], [], _DAY)[0]
    settings = {"stop": "fixed", "fallback": "none", "orders_sec": 60}
    mon = sa.Monitor(path=tmp_path / "m.json", sender=lambda a: None)
    stop, rule = mon.stop_of(trade, settings)
    assert stop == pytest.approx(2.00) and rule["source"] == "computed"
    # On Schwab's orders with none read yet: unknown, whatever the fallback.
    assert mon.stop_of(trade, {**settings, "stop": "schwab", "fallback": "fixed"}) is None

    class _Book:
        def __init__(self, stops):
            self._stops = stops

        def stops(self, label, settings):
            return self._stops

    symbols = trade["symbols"]
    mon = sa.Monitor(path=tmp_path / "m.json", sender=lambda a: None,
                     orders=_Book([{"symbols": symbols, "price": 1.50, "trail": None}]))
    assert mon.stop_of(trade, {**settings, "stop": "schwab"})[0] == 1.50
    mon = sa.Monitor(path=tmp_path / "m.json", sender=lambda a: None, orders=_Book([]))
    assert mon.stop_of(trade, {**settings, "stop": "schwab"}) is None
    assert mon.stop_of(trade, {**settings, "stop": "schwab", "fallback": "fixed"})[0] \
        == pytest.approx(2.00)


def test_a_trade_that_was_sold_gets_no_progress(config):
    """Its order filled and the next read of the positions will drop it: until
    then its row keeps the dash, not a reading against a computed stop."""
    model = {"accounts": [{"label": "Trading", "positions": _spread(1.30)}]}
    monitor = _Monitor(None)
    for sold, rows in ((True, 0), (False, 1)):
        monitor.sold = sold
        payload = _payload(model)
        pg.attach(payload, model, today=_DAY, monitor=monitor)
        assert len(payload["account_groups"][0]["progress_rows"]) == rows


# ── the Exits button (2026-12-19) ────────────────────────────────────────────

def _exits_row(config, have):
    model = {"accounts": [{"label": "Trading", "positions": _spread(1.30)}]}
    payload = _payload(model)
    payload["account_groups"][0]["option_rows"] = [{"row_id": "a0:opt:0"}]
    pg.attach(payload, model, today=_DAY, monitor=_Monitor(None, exits=have))
    return payload["account_groups"][0]["option_rows"][0]


def test_a_trade_with_no_exits_carries_what_its_exits_button_writes(config):
    row = _exits_row(config, {"stop": False, "limit": False})
    assert row["verdict"] == "Behind"                  # the rest of the row still filled
    assert row["exits_spec"] == {
        "symbol": "SPY", "contracts": 2, "price": 1.00, "debit": False,
        "missing": ["limit", "stop"],
        "legs": [{"kind": "put", "side": "short", "strike": 600.0, "qty": 1,
                  "expiration": "2026-12-18"},
                 {"kind": "put", "side": "long", "strike": 595.0, "qty": 1,
                  "expiration": "2026-12-18"}],
        "title": "SPY Put Credit Spread 600.00/595.00 · 2026-12-18"}


def test_the_exits_spec_names_only_the_missing_exit(config):
    assert _exits_row(config, {"stop": True, "limit": False})["exits_spec"]["missing"] \
        == ["limit"]
    assert _exits_row(config, {"stop": False, "limit": True})["exits_spec"]["missing"] \
        == ["stop"]


def test_no_exits_button_with_both_exits_working_or_when_it_cannot_be_told(config):
    assert "exits_spec" not in _exits_row(config, {"stop": True, "limit": True})
    assert "exits_spec" not in _exits_row(config, None)


def test_exit_legs_are_per_unit():
    """A butterfly's body is two a unit: the legs divide by the units held."""
    body = {"symbol": "SPY   261218P00600000", "quantity": -4}
    wings = [{"symbol": "SPY   261218P00605000", "quantity": 2},
             {"symbol": "SPY   261218P00595000", "quantity": 2}]
    legs, units = pg.exit_legs({"contracts": 2, "legs": [wings[0], body, wings[1]]})
    assert units == 2 and [l["qty"] for l in legs] == [1, 2, 1]
    assert pg.exit_legs({"contracts": 3, "legs": [body]}) is None       # 4 / 3
    assert pg.exit_legs({"contracts": 1, "legs": [{"symbol": "AAPL", "quantity": 1}]}) is None
