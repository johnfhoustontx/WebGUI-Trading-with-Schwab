"""Tests for the portfolio compute module (Task #20).

``compute`` is the NiceGUI-free engine layer: it builds the portfolio model from
``portfolio-analyzer/src``, computes the slow per-symbol baselines, and formats
the whole thing into display-ready rows via that app's ``view_model`` — the same
orchestration the legacy desktop ``portfolio_analyzer.py`` did across its worker
thread + Tk redraws. Everything is defensive (degrades, never raises) and offline
here: ``data`` is a fake and ``classify`` is injected so no proxy/network/heavy
classifier is touched.
"""
import pandas as pd
import pytest

from services.portfolio_svc import compute


def _flat_classify(_underlying):
    return {"sector": "Technology", "sector_etf": "XLK"}


class _FakeData:
    """Minimal stand-in for ``PortfolioData`` (offline, injectable)."""

    def __init__(self, positions=None, history=None, account_hash="ACC",
                 transactions=None, raise_positions=False, raise_history=False):
        self._positions = positions or []
        self._history = history or {}
        self._account_hash = account_hash
        self._transactions = transactions or []
        self._raise_positions = raise_positions
        self._raise_history = raise_history
        self.by_account = None

    def get_positions(self):
        if self._raise_positions:
            raise RuntimeError("boom")
        return self._positions

    def get_account_positions(self, fills_on=None, fills_from=None):
        """One account holding every position, unless ``by_account`` is set.
        With ``fills_on`` each account carries ``fills`` (``self.fills``)."""
        if self._raise_positions:
            raise RuntimeError("boom")
        self.fills_on, self.fills_from = fills_on, fills_from
        if self.by_account is not None:
            accounts = self.by_account
        else:
            accounts = [{"account_number": "00001111", "positions": self._positions}]
        if fills_on:
            accounts = [{**a, "fills": self.fills} for a in accounts]
        return accounts

    fills = None
    closes = None
    fills_on = "not asked"

    def get_option_closes(self, symbols):
        if self.closes is None:
            raise RuntimeError("quotes down")
        self.asked_closes = sorted(symbols)
        return self.closes

    def get_daily_history(self, symbol, months=12):
        if self._raise_history:
            raise RuntimeError("boom")
        return self._history.get(symbol)

    def first_account_hash(self):
        return self._account_hash

    def account_hashes(self):
        return [self._account_hash] if self._account_hash else []

    def get_transactions(self, account_hash, start, end):
        return self._transactions


def _equity_position(symbol="AAPL", mv=1100.0):
    return {"symbol": symbol, "underlying": symbol, "asset_type": "EQUITY",
            "quantity": 10, "avg_price": 100.0, "market_value": mv,
            "day_pl": 10.0, "total_pl": 100.0}


def _hist(closes):
    n = len(closes)
    dates = pd.date_range("2026-01-02", periods=n, freq="D")
    return pd.DataFrame({"datetime": dates, "open": closes, "high": closes,
                         "low": closes, "close": closes, "volume": [1000] * n})


# --- baseline_signature (recompute-only-when-changed) ----------------------

def _eq_holding(symbol="AAPL", etf="XLK"):
    return {"symbol": symbol, "sector_etf": etf, "asset_type": "EQUITY"}


_BUY = {"instruction": "BUY", "symbol": "AAPL", "quantity": 10, "price": 150.0,
        "trade_date": "2026-01-02"}


def test_baseline_signature_stable_for_same_inputs():
    model = {"holdings": [_eq_holding()], "sectors": []}
    s1 = compute.baseline_signature(model, [_BUY], day="2026-06-19")
    s2 = compute.baseline_signature(model, [dict(_BUY)], day="2026-06-19")
    assert s1 == s2


def test_baseline_signature_changes_on_new_holding():
    base = {"holdings": [_eq_holding()], "sectors": []}
    more = {"holdings": [_eq_holding(), _eq_holding("MSFT", "XLK")], "sectors": []}
    assert (compute.baseline_signature(base, [_BUY], day="2026-06-19")
            != compute.baseline_signature(more, [_BUY], day="2026-06-19"))


def test_baseline_signature_changes_on_new_trade():
    model = {"holdings": [_eq_holding()], "sectors": []}
    extra = dict(_BUY, quantity=5, trade_date="2026-02-02")
    assert (compute.baseline_signature(model, [_BUY], day="2026-06-19")
            != compute.baseline_signature(model, [_BUY, extra], day="2026-06-19"))


def test_baseline_signature_changes_on_day():
    model = {"holdings": [_eq_holding()], "sectors": []}
    assert (compute.baseline_signature(model, [_BUY], day="2026-06-19")
            != compute.baseline_signature(model, [_BUY], day="2026-06-20"))


def test_baseline_signature_ignores_non_equity():
    eq = {"holdings": [_eq_holding()], "sectors": []}
    plus_opt = {"holdings": [_eq_holding(),
                             {"symbol": "AAPL_OPT", "asset_type": "OPTION"}],
                "sectors": []}
    assert (compute.baseline_signature(eq, [_BUY], day="2026-06-19")
            == compute.baseline_signature(plus_opt, [_BUY], day="2026-06-19"))


# --- format_payload --------------------------------------------------------

def test_format_payload_builds_display_rows():
    model = {
        "holdings": [{"symbol": "AAPL", "asset_type": "EQUITY",
                      "sector": "Technology", "sector_etf": "XLK",
                      "quantity": 10, "avg_price": 100.0, "market_value": 1100.0,
                      "day_pl": 10.0, "total_pl": 100.0,
                      "vs_sector_rs": {"1M": 110.0}, "since_purchase_excess": 0.05}],
        "sectors": [{"sector": "Technology", "weight": 1.0,
                     "benchmark_delta": 0.02}],
    }
    payload = compute.format_payload(model, {}, proxy_up=True, streaming=True,
                                     errors=[])
    assert payload["holdings_rows"][0]["symbol"] == "AAPL"
    assert payload["holdings_rows"][0]["market_value"] == "$1,100.00"
    assert payload["sector_rows"][0]["weight"] == "100.00%"
    assert isinstance(payload["performance_rows"], list)
    # a card + a suggestion exist for the holding (REVIEW with no baseline)
    assert "AAPL" in payload["suggestions"]
    assert payload["suggestions"]["AAPL"]
    assert payload["proxy_up"] is True and payload["streaming"] is True
    assert payload["errors"] == []
    assert payload["timestamp"]


def test_format_payload_empty_model():
    payload = compute.format_payload({"holdings": [], "sectors": []}, {},
                                     proxy_up=False, streaming=False,
                                     errors=["x"])
    assert payload["holdings_rows"] == []
    assert payload["sector_rows"] == []
    assert payload["performance_rows"] == []
    assert payload["suggestions"] == {}
    assert payload["errors"] == ["x"]


# --- build_raw_model -------------------------------------------------------

def test_build_raw_model_classifies():
    data = _FakeData(positions=[_equity_position()])
    model, errs = compute.build_raw_model(data, trades=[], benchmark={},
                                          classify=_flat_classify)
    assert errs == []
    assert model["holdings"][0]["symbol"] == "AAPL"
    assert model["holdings"][0]["sector"] == "Technology"
    assert model["sectors"][0]["sector"] == "Technology"


def test_build_raw_model_defensive_on_error():
    data = _FakeData(raise_positions=True)
    model, errs = compute.build_raw_model(data, trades=[], benchmark={},
                                          classify=_flat_classify)
    assert model == {"holdings": [], "sectors": []}
    assert errs and all("boom" in e for e in errs)


# --- positions by account ----------------------------------------------------

def _opt_position(symbol, qty, avg, mv):
    return {"symbol": symbol, "underlying": "SPY", "asset_type": "OPTION",
            "quantity": qty, "avg_price": avg, "market_value": mv,
            "day_pl": 0.0, "total_pl": 0.0}


def test_build_raw_model_keeps_each_account_and_merges_the_book(monkeypatch):
    monkeypatch.setattr(compute.live_orders_config, "accounts",
                        lambda: [{"last4": "1191", "alias": "Trading account",
                                  "default": True}])
    data = _FakeData()
    data.by_account = [
        {"account_number": "12341191", "positions": [_equity_position(mv=1100.0)]},
        {"account_number": "99996763", "positions": [_equity_position(mv=550.0)]},
    ]
    model, errs = compute.build_raw_model(data, trades=[], benchmark={},
                                          classify=_flat_classify)
    assert errs == []
    # the whole book is one AAPL row (the proxy's fold), as before
    assert [h["symbol"] for h in model["holdings"]] == ["AAPL"]
    assert model["holdings"][0]["market_value"] == 1650.0
    # and each account keeps its own, under its alias or its place in line
    assert [a["label"] for a in model["accounts"]] == ["Trading account", "Account 2"]
    assert model["accounts"][1]["positions"][0]["market_value"] == 550.0


def test_an_ira_account_is_shown_after_the_others(monkeypatch):
    monkeypatch.setattr(compute.live_orders_config, "accounts",
                        lambda: [{"last4": "1191", "alias": "Roth IRA",
                                  "default": False},
                                 {"last4": "6763", "alias": "Trading account",
                                  "default": True}])
    data = _FakeData()
    data.by_account = [
        {"account_number": "12341191", "positions": [_equity_position(mv=1100.0)]},
        {"account_number": "99996763", "positions": [_equity_position(mv=550.0)]},
    ]
    accounts = compute.fetch_accounts(data)
    assert [a["label"] for a in accounts] == ["Trading account", "Roth IRA"]
    # each account keeps its own positions through the move
    assert accounts[0]["positions"][0]["market_value"] == 550.0
    # and the words are the configured ones: with none, Schwab's order stands
    monkeypatch.setattr(compute.portfolio_config, "holdings_last", lambda: [])
    assert [a["label"] for a in compute.fetch_accounts(data)] == [
        "Roth IRA", "Trading account"]


def test_no_account_number_reaches_the_payload(monkeypatch):
    monkeypatch.setattr(compute.live_orders_config, "accounts", lambda: [])
    data = _FakeData()
    data.by_account = [{"account_number": "12341191",
                        "positions": [_equity_position()]}]
    model, _errs = compute.build_raw_model(data, trades=[], benchmark={},
                                           classify=_flat_classify)
    payload = compute.format_payload(model, {}, proxy_up=True, streaming=False,
                                     errors=[])
    text = repr(payload)
    assert "1191" not in text and "12341191" not in text
    assert payload["account_groups"][0]["account"] == "Account 1"


def test_each_accounts_cash_reaches_its_card(monkeypatch):
    monkeypatch.setattr(compute.live_orders_config, "accounts", lambda: [])
    data = _FakeData()
    data.by_account = [
        {"account_number": "1", "positions": [_equity_position(mv=1100.0)],
         "cash": 400.0},
        {"account_number": "2", "positions": [_equity_position(mv=550.0)]},
    ]
    model, _ = compute.build_raw_model(data, trades=[], benchmark={},
                                       classify=_flat_classify)
    groups = compute.format_payload(model, {}, proxy_up=True, streaming=False,
                                    errors=[])["account_groups"]
    assert (groups[0]["free_cash"], groups[0]["net_liq"]) == ("$400.00", "$1,500.00")
    # an account the proxy sent no cash for shows none, not its market value
    assert (groups[1]["free_cash"], groups[1]["net_liq"]) == ("—", "—")


def test_build_raw_model_falls_back_to_the_merged_book():
    class _NoByAccount(_FakeData):
        def get_account_positions(self, fills_on=None, fills_from=None):
            raise RuntimeError("one route down")

    data = _NoByAccount(positions=[_equity_position()])
    model, errs = compute.build_raw_model(data, trades=[], benchmark={},
                                          classify=_flat_classify)
    assert "accounts" not in model
    assert model["holdings"][0]["symbol"] == "AAPL"
    assert errs and "by account" in errs[0]
    payload = compute.format_payload(model, {}, proxy_up=True, streaming=False,
                                     errors=errs)
    assert [g["account"] for g in payload["account_groups"]] == ["All accounts"]


def test_format_payload_groups_shares_and_spreads_per_account(monkeypatch):
    monkeypatch.setattr(compute.live_orders_config, "accounts", lambda: [])
    data = _FakeData()
    data.by_account = [{"account_number": "1", "positions": [
        _equity_position(),
        _opt_position("SPY   261218P00600000", -1, 3.0, -250.0),
        _opt_position("SPY   261218P00595000", 1, 1.0, 100.0),
    ]}]
    model, _ = compute.build_raw_model(data, trades=[], benchmark={},
                                       classify=_flat_classify)
    group = compute.format_payload(model, {}, proxy_up=True, streaming=False,
                                   errors=[])["account_groups"][0]
    assert [r["symbol"] for r in group["shares_rows"]] == ["AAPL"]
    assert len(group["option_rows"]) == 1
    row = group["option_rows"][0]
    assert row["name"] == "SPY Put Credit Spread"
    assert row["strikes"] == "600.00 / 595.00"
    assert (row["strike_short"], row["strike_long"]) == ("600.00", "595.00")
    assert row["trade_price"] == "2.00" and row["price"] == "1.50"


# --- compute_baselines -----------------------------------------------------

def test_compute_baselines_happy_and_skips_non_equity():
    model = {"holdings": [
        {"symbol": "AAPL", "asset_type": "EQUITY", "sector_etf": "XLK",
         "avg_price": 100.0},
        {"symbol": "SPX 240621C", "asset_type": "OPTION", "sector_etf": "XLK"},
    ]}
    data = _FakeData(history={"AAPL": _hist([100, 101, 102, 103, 104]),
                             "XLK": _hist([50, 50.5, 51, 51.5, 52]),
                             "SPY": _hist([400, 401, 402, 403, 404])})
    baselines = compute.compute_baselines(data, model, trades=[])
    assert "AAPL" in baselines
    assert baselines["AAPL"]["symbol"] == "AAPL"
    assert "SPX 240621C" not in baselines  # options skipped


def test_compute_baselines_defensive():
    model = {"holdings": [{"symbol": "AAPL", "asset_type": "EQUITY",
                           "sector_etf": "XLK", "avg_price": 100.0}]}
    data = _FakeData(raise_history=True)
    # A history failure for SPY/symbol must not raise — just yields no baseline.
    assert compute.compute_baselines(data, model, trades=[]) == {}


# --- load_trades -----------------------------------------------------------

def test_load_trades_reads_store_and_survives_sync(tmp_path):
    store = tmp_path / "entries.json"
    store.write_text('{"last_sync": "2026-06-16", "trades": ['
                     '{"trade_id": "t1", "symbol": "AAPL", "asset_type": "EQUITY",'
                     ' "underlying": "AAPL", "quantity": 10, "price": 100.0,'
                     ' "instruction": "BUY", "trade_date": "2026-01-02"}]}',
                     encoding="utf-8")
    data = _FakeData(account_hash=None)  # no account -> sync no-ops
    trades = compute.load_trades(data, path=store, today="2026-06-16")
    assert len(trades) == 1 and trades[0]["symbol"] == "AAPL"


def test_load_trades_missing_store_is_empty(tmp_path):
    data = _FakeData(account_hash=None)
    assert compute.load_trades(data, path=tmp_path / "nope.json",
                               today="2026-06-16") == []


# --- proxy_up + re-exports -------------------------------------------------

def test_proxy_up(monkeypatch):
    monkeypatch.setattr(compute._proxy, "health", lambda: {"up": True})
    assert compute.proxy_up() is True
    monkeypatch.setattr(compute._proxy, "health", lambda: {"up": False})
    assert compute.proxy_up() is False
    monkeypatch.setattr(compute._proxy, "health",
                        lambda: (_ for _ in ()).throw(RuntimeError()))
    assert compute.proxy_up() is False


def test_apply_tick_and_stream_symbols():
    model = {"holdings": [{"symbol": "AAPL", "asset_type": "EQUITY",
                           "sector": "Technology", "sector_etf": "XLK",
                           "quantity": 10, "avg_price": 100.0,
                           "market_value": 1000.0}],
             "sectors": [{"sector": "Technology", "weight": 1.0}]}
    out = compute.apply_tick(model, {"symbol": "AAPL", "last": 110.0,
                                     "net_change": 1.0})
    assert out["holdings"][0]["market_value"] == 1100.0
    assert compute.stream_symbols(model) == ["AAPL", "XLK", "SPY"]



# --- the Name column --------------------------------------------------------

def test_a_share_without_schwabs_name_gets_one_from_a_single_quote_call(monkeypatch):
    monkeypatch.setattr(compute.live_orders_config, "accounts", lambda: [])
    monkeypatch.setattr(compute, "_NAMES", {})
    asked = []

    class _Named(_FakeData):
        def get_names(self, symbols):
            asked.append(sorted(symbols))
            return {"AAPL": "Apple Inc"}

    data = _Named()
    named = dict(_equity_position(), symbol="MSFT", description="MICROSOFT CORP")
    data.by_account = [
        {"account_number": "1", "positions": [_equity_position()]},
        {"account_number": "2", "positions": [
            named, _opt_position("SPY   261218P00600000", -1, 3.0, -250.0)]},
    ]
    accounts = compute.fetch_accounts(data)
    # one call, only for the share Schwab sent no name for (never an option)
    assert asked == [["AAPL"]]
    assert accounts[0]["positions"][0]["description"] == "Apple Inc"
    assert accounts[1]["positions"][0]["description"] == "MICROSOFT CORP"


def test_a_failed_name_lookup_leaves_the_positions_standing(monkeypatch):
    monkeypatch.setattr(compute.live_orders_config, "accounts", lambda: [])
    monkeypatch.setattr(compute, "_NAMES", {})

    class _Down(_FakeData):
        def get_names(self, symbols):
            raise RuntimeError("quotes down")

    data = _Down()
    data.by_account = [{"account_number": "1", "positions": [_equity_position()]}]
    accounts = compute.fetch_accounts(data)
    assert accounts[0]["positions"][0]["symbol"] == "AAPL"
    assert not accounts[0]["positions"][0].get("description")


def test_a_name_is_asked_for_once_per_process(monkeypatch):
    monkeypatch.setattr(compute.live_orders_config, "accounts", lambda: [])
    monkeypatch.setattr(compute, "_NAMES", {})
    asked = []

    class _Named(_FakeData):
        def get_names(self, symbols):
            asked.append(sorted(symbols))
            return {"AAPL": "Apple Inc"}

    for _ in range(2):
        data = _Named()
        data.by_account = [{"account_number": "1",
                            "positions": [_equity_position()]}]
        accounts = compute.fetch_accounts(data)
        assert accounts[0]["positions"][0]["description"] == "Apple Inc"
    assert asked == [["AAPL"]]                  # the second build asked nothing


# --- the option legs' day P/L (2026-12-02) -----------------------------------
# Schwab's currentDayProfitLoss on the short SOFI 13.50 put was +$1,671 when the
# leg moved about +$180, and the Put Debit Spread beside it read +153%.

_P145, _P140, _P135 = ("SOFI  261204P00014500", "SOFI  261204P00014000",
                       "SOFI  261204P00013500")


def _ct(hour, minute=0, day=2):
    import datetime as _d
    return _d.datetime(2026, 12, day, hour, minute, tzinfo=compute._CT)


_IN_SESSION = _ct(11, 25)


def _leg(symbol, qty, avg, mv, day, total):
    return {"symbol": symbol, "underlying": "SOFI", "asset_type": "OPTION",
            "quantity": qty, "avg_price": avg, "market_value": mv,
            "day_pl": day, "total_pl": total}


def _sofi_data(with_history=False):
    data = _FakeData(positions=[
        _leg(_P145, 22.0, 0.576609, 1496.0, -132.0, 227.4602),
        _leg(_P140, 20.0, 0.40, 630.0, -170.0, -170.0),
        _leg(_P135, -42.0, 0.130821238095, -483.0, 1671.0, 66.4492)])
    data.fills = [
        {"symbol": _P140, "asset_type": "OPTION", "quantity": 20.0, "price": 0.40,
         "instruction": "BUY", "trade_date": "2026-12-02"},
        {"symbol": _P135, "asset_type": "OPTION", "quantity": 20.0, "price": 0.15,
         "instruction": "SELL", "trade_date": "2026-12-02"}]
    if with_history:
        data.fills = [
            {"trade_id": "1", "symbol": _P145, "asset_type": "OPTION", "quantity": 22.0,
             "price": 0.57, "instruction": "BUY", "trade_date": "2026-12-01"},
            {"trade_id": "2", "symbol": _P135, "asset_type": "OPTION", "quantity": 22.0,
             "price": 0.12, "instruction": "SELL", "trade_date": "2026-12-01"},
        ] + data.fills
    data.closes = {_P145: 0.74, _P140: 0.3897, _P135: 0.165}
    return data


def test_option_legs_day_pl_is_rebuilt_from_the_days_fills(monkeypatch):
    monkeypatch.setattr(compute.live_orders_config, "accounts", lambda: [])
    data = _sofi_data()
    accounts = compute.fetch_accounts(data, day="2026-12-02", today="2026-12-02",
                                      now=_IN_SESSION)
    # the fills of the lots window ([holdings] lots_lookback_days, 90)
    assert (data.fills_from, data.fills_on) == ("2026-09-03", "2026-12-02")
    assert data.asked_closes == sorted([_P145, _P140, _P135])
    days = {p["symbol"]: p["day_pl"] for p in accounts[0]["positions"]}
    assert days[_P145] == pytest.approx(-132.0)
    assert days[_P140] == pytest.approx(-170.0)
    assert days[_P135] == pytest.approx(180.0)            # Schwab said +1,671
    # the fills are read here and never reach the model
    assert set(accounts[0]) == {"label", "positions", "cash"}
    # each leg carries yesterday's close; today's fills alone do not rebuild
    # the short leg's 42 contracts, so it has no lots (split by count)...
    short = accounts[0]["positions"][2]
    assert short["prev_close"] == 0.165 and "lots" not in short
    # ...and with the 12-01 fills in the window it does
    short = compute.fetch_accounts(_sofi_data(with_history=True), day="2026-12-02",
                                   today="2026-12-02", now=_IN_SESSION)[0]["positions"][2]
    assert [(lot["qty"], lot["price"], lot["today"]) for lot in short["lots"]] \
        == [(-22.0, 0.12, False), (-20.0, 0.15, True)]
    assert short["day_pl"] == pytest.approx(180.0)


def test_the_sofi_spread_no_longer_reads_plus_153_percent(monkeypatch):
    monkeypatch.setattr(compute.live_orders_config, "accounts", lambda: [])
    monkeypatch.setattr(compute, "_now_ct", lambda: _IN_SESSION)
    model, _ = compute.build_raw_model(_sofi_data(with_history=True), trades=[],
                                       benchmark={}, classify=_flat_classify)
    rows = compute.format_payload(model, {}, proxy_up=True, streaming=False,
                                  errors=[])["account_groups"][0]["option_rows"]
    row = next(r for r in rows if r["strikes"] == "13.50 / 14.50")
    # the price was always right: 0.68 - 0.115 at the 11:25 read (0.57 on the
    # screenshot a few minutes earlier, with the 14.50 put at 0.69)
    assert row["price"] == "0.56"
    # the short leg split by its lots: this spread holds the 22 sold 12-01
    assert row["day_pl"] == "-$22.00"                      # was +$765.29
    assert row["change_pct"] == "-1.74%"                   # was +153.14%
    assert row["trade_price"] == "0.46"                    # 0.45 + fees
    today = next(r for r in rows if r["strikes"] == "13.50 / 14.00")
    assert (today["trade_price"], today["day_pl"], today["change_pct"]) == (
        "0.25", "-$100.00", "-20.00%")                     # was 0.27, +$645.71


def test_no_trading_day_and_no_fills_keep_schwabs_figures(monkeypatch):
    monkeypatch.setattr(compute.live_orders_config, "accounts", lambda: [])
    data = _sofi_data()
    accounts = compute.fetch_accounts(data, day=None)       # not a trading day
    assert accounts[0]["positions"][2]["day_pl"] == 1671.0
    data = _sofi_data()
    data.fills = None                                       # the fills read failed
    accounts = compute.fetch_accounts(data, day="2026-12-02", now=_IN_SESSION)
    assert accounts[0]["positions"][2]["day_pl"] == 1671.0


def test_no_closes_keeps_schwabs_figure_on_a_leg_held_overnight(monkeypatch):
    monkeypatch.setattr(compute.live_orders_config, "accounts", lambda: [])
    data = _sofi_data()
    data.closes = None                                      # the quotes call failed
    days = [p["day_pl"] for p in
            compute.fetch_accounts(data, day="2026-12-02", now=_IN_SESSION)[0]["positions"]]
    # the 14.00 put was all bought today: its fill is its basis, no close needed
    assert days == pytest.approx([-132.0, -170.0, 1671.0])


# --- after the close Schwab's closePrice is today's close (2026-12-02) ---------
# At 21:39 CT every SOFI leg's closePrice equalled its mark, so each leg held
# overnight read a day P/L of 0. The closes read during the session are kept.

def _rolled(data):
    """The quotes after Schwab's evening roll: closePrice is today's close."""
    data.closes = {_P145: 0.68, _P140: 0.315, _P135: 0.115}
    return data


def _days(accounts):
    return [p["day_pl"] for p in accounts[0]["positions"]]


def test_after_the_close_the_closes_read_in_the_session_are_used(monkeypatch):
    monkeypatch.setattr(compute.live_orders_config, "accounts", lambda: [])
    session = _days(compute.fetch_accounts(_sofi_data(), day="2026-12-02",
                                           now=_IN_SESSION))
    # a restart after the close reads them back from the file
    evening = compute.fetch_accounts(_rolled(_sofi_data()), day="2026-12-02",
                                     now=_ct(21, 39))
    assert session == pytest.approx([-132.0, -170.0, 180.0])
    assert _days(evening) == pytest.approx(session)
    assert evening[0]["positions"][0]["prev_close"] == 0.74      # not 0.68


def test_after_the_close_with_nothing_remembered_schwabs_figure_stands(monkeypatch):
    monkeypatch.setattr(compute.live_orders_config, "accounts", lambda: [])
    evening = compute.fetch_accounts(_rolled(_sofi_data()), day="2026-12-02",
                                     now=_ct(21, 39))
    # never 0 off the rolled close: the legs held overnight keep Schwab's
    # figure, and the 14.00 put, all bought today, needs no close
    assert _days(evening) == pytest.approx([-132.0, -170.0, 1671.0])
    assert "prev_close" not in evening[0]["positions"][0]


def test_before_the_open_the_quotes_close_is_used_and_not_remembered(
        monkeypatch, prior_closes_file):
    monkeypatch.setattr(compute.live_orders_config, "accounts", lambda: [])
    days = _days(compute.fetch_accounts(_sofi_data(), day="2026-12-02",
                                        now=_ct(7, 0)))
    assert days == pytest.approx([-132.0, -170.0, 180.0])
    assert not prior_closes_file.exists()


def test_session_day_is_the_central_date_on_a_trading_day_only():
    import datetime as _d
    ct = compute._CT
    assert compute._session_day(_d.datetime(2026, 12, 2, 10, 0, tzinfo=ct)) == "2026-12-02"
    assert compute._session_day(_d.datetime(2026, 12, 5, 10, 0, tzinfo=ct)) is None
    assert compute._session_day(_d.datetime(2026, 12, 25, 10, 0, tzinfo=ct)) is None
