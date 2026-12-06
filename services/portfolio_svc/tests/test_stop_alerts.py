"""The stop monitor: which trades are watched, where the stop is, and that a
notice goes out once when the mark is close and once when it is through."""
import datetime as dt

import pytest

from services.portfolio_svc import stop_alerts as sa
from services.portfolio_svc.state import PortfolioState
from shared import market_calendar as mc
from shared import portfolio_config

_SETTINGS = {"enabled": True, "skip": ["IRA"], "stop": "fixed", "fallback": "none",
             "near_pct": 20.0, "interval_sec": 5, "confirm_sec": 15,
             "orders_sec": 60, "orders_lookback_days": 60}
_TOS = {"stop_type": "trailing",
        "credit": {"stop_pct": 100.0, "trail_pct": 100.0, "target_pct": 50.0},
        "debit": {"stop_pct": 50.0, "trail_pct": 50.0, "target_pct": 70.0}}
_FIXED = {"credit": {"kind": "fixed", "source": "computed", "pct": 100.0},
          "debit": {"kind": "fixed", "source": "computed", "pct": 50.0}}
_TRAIL = {"credit": {"kind": "trailing", "unit": "percent", "source": "computed",
                     "offset": 100.0},
          "debit": {"kind": "trailing", "unit": "percent", "source": "computed",
                    "offset": 50.0}}
_SHORT = "SPY   261218P00600000"
_LONG = "SPY   261218P00595000"


def _by_side(rules):
    return lambda trade: rules[trade["side"]]


def _stop_order(price=None, *, kind="STOP", status="WORKING", symbols=(_SHORT, _LONG), **more):
    order = {"orderType": kind, "status": status, "orderStrategyType": "SINGLE",
             "orderLegCollection": [
                 {"instruction": "BUY_TO_CLOSE" if s == _SHORT else "SELL_TO_CLOSE",
                  "quantity": 2, "instrument": {"assetType": "OPTION", "symbol": s}}
                 for s in symbols], **more}
    if price is not None:
        order["stopPrice"] = price
    return order
_DAY = "2026-12-01"
_OPEN = dt.datetime(2026, 12, 1, 10, 0, tzinfo=mc.CT)      # a Tuesday, in session
_CLOSED = dt.datetime(2026, 12, 1, 18, 0, tzinfo=mc.CT)


def _leg(strike, qty, avg, mark, right="P"):
    occ = f"SPY   261218{right}{int(strike * 1000):08d}"
    return {"symbol": occ, "underlying": "SPY", "asset_type": "OPTION",
            "quantity": qty, "avg_price": avg,
            "market_value": None if mark is None else qty * mark * 100}


def _credit_spread(mark_short, mark_long, qty=2):
    """A 600/595 put credit spread opened for 1.00 (2.50 - 1.50)."""
    return [_leg(600, -qty, 2.50, mark_short), _leg(595, qty, 1.50, mark_long)]


def _accounts(positions, label="Trading"):
    return [{"label": label, "positions": positions}]


def _one(positions, label="Trading"):
    trades = sa.watched_trades(_accounts(positions, label), ["IRA"], _DAY)
    assert len(trades) == 1
    return trades[0]


# ── the trades ───────────────────────────────────────────────────────────────

def test_a_vertical_spread_is_one_trade_priced_as_a_spread():
    t = _one(_credit_spread(3.00, 1.60))
    assert t["side"] == "credit"
    assert t["entry"] == pytest.approx(1.00)
    assert t["mark"] == pytest.approx(1.40)       # what it costs to buy back
    assert t["contracts"] == 2
    assert t["strikes"] == "600.00/595.00"
    assert "Trading" in t["key"] and "SPY" in t["key"]
    assert t["symbols"] == (_LONG, _SHORT)


def test_a_debit_spread_and_single_options_take_their_own_side():
    debit = _one([_leg(600, 1, 4.00, 3.00, "C"), _leg(605, -1, 2.00, 1.50, "C")])
    assert (debit["side"], debit["entry"], debit["mark"]) == \
        ("debit", pytest.approx(2.00), pytest.approx(1.50))
    long_ = _one([_leg(600, 3, 2.00, 1.10, "C")])
    assert (long_["side"], long_["entry"], long_["mark"]) == \
        ("debit", pytest.approx(2.00), pytest.approx(1.10))
    short = _one([_leg(600, -1, 2.00, 3.50)])
    assert (short["side"], short["entry"], short["mark"]) == \
        ("credit", pytest.approx(2.00), pytest.approx(3.50))


def test_a_leg_with_no_value_or_a_mark_at_zero_is_no_reading():
    assert _one(_credit_spread(3.00, None))["mark"] is None
    assert _one(_credit_spread(float("nan"), 1.0))["mark"] is None
    # The long leg worth more than the short: no cost to close, so no reading.
    assert _one(_credit_spread(1.00, 1.20))["mark"] is None


def test_skipped_accounts_expired_trades_and_shares_are_not_watched():
    spread = _credit_spread(3.00, 1.60)
    assert sa.watched_trades(_accounts(spread, "Roth IRA"), ["IRA"], _DAY) == []
    assert len(sa.watched_trades(_accounts(spread, "Roth IRA"), [], _DAY)) == 1
    assert sa.watched_trades(_accounts(spread), ["IRA"], "2026-12-19") == []
    assert len(sa.watched_trades(_accounts(spread), ["IRA"], "2026-12-18")) == 1
    share = {"symbol": "AAPL", "asset_type": "EQUITY", "quantity": 10,
             "avg_price": 100.0, "market_value": 900.0}
    assert sa.watched_trades(_accounts([share]), ["IRA"], _DAY) == []


def test_a_trade_with_no_opening_price_is_not_watched():
    legs = _credit_spread(3.00, 1.60)
    legs[0]["avg_price"] = None
    assert sa.watched_trades(_accounts(legs), ["IRA"], _DAY) == []


# ── the stop ─────────────────────────────────────────────────────────────────

def test_the_computed_rule_follows_thinkorswim_unless_told():
    assert sa.computed_rules("thinkorswim", _TOS) == _TRAIL
    assert sa.computed_rules("fixed", _TOS) == _FIXED
    assert sa.computed_rules("trailing", _TOS) == _TRAIL
    assert sa.computed_rules("none", _TOS) is None
    tos = {**_TOS, "stop_type": "fixed", "credit": {**_TOS["credit"], "stop_pct": 150.0}}
    assert sa.computed_rules("thinkorswim", tos)["credit"]["pct"] == 150.0


def test_fixed_stop_levels():
    assert sa.stop_level("credit", 1.00, 0.40, _FIXED["credit"]) == (pytest.approx(2.00), 1.00)
    assert sa.stop_level("debit", 2.00, 3.00, _FIXED["debit"]) == (pytest.approx(1.00), 2.00)


def test_trailing_stop_follows_the_best_mark():
    assert sa.best_mark("credit", 1.00, 0.60, None) == 0.60
    assert sa.best_mark("credit", 1.00, 0.90, 0.60) == 0.60       # never gives back
    assert sa.best_mark("credit", 1.00, 1.50, None) == 1.00       # never worse than the entry
    assert sa.best_mark("debit", 2.00, 3.00, 2.50) == 3.00
    assert sa.best_mark("debit", 2.00, None, None) == 2.00
    assert sa.stop_level("credit", 1.00, 0.60, _TRAIL["credit"]) == (pytest.approx(1.20), 0.60)
    assert sa.stop_level("debit", 2.00, 3.00, _TRAIL["debit"]) == (pytest.approx(1.50), 3.00)
    by_value = {"kind": "trailing", "unit": "value", "source": "schwab", "offset": 0.50}
    assert sa.stop_level("credit", 1.00, 0.60, by_value) == (pytest.approx(1.10), 0.60)
    assert sa.stop_level("debit", 2.00, 3.00, by_value) == (pytest.approx(2.50), 3.00)


def test_a_working_orders_stop_is_its_own_price():
    rule = {"kind": "order", "source": "schwab", "price": 1.75}
    assert sa.stop_level("credit", 1.00, 0.40, rule) == (1.75, 1.00)


# ── the working stop orders ──────────────────────────────────────────────────

def test_working_stops_finds_live_stop_orders_children_included():
    orders = [
        # An opening order that filled, its exits still working under it.
        {"orderType": "NET_CREDIT", "status": "FILLED", "orderStrategyType": "TRIGGER",
         "orderLegCollection": [{"instrument": {"symbol": _SHORT}}],
         "childOrderStrategies": [{"orderStrategyType": "OCO", "childOrderStrategies": [
             {"orderType": "NET_DEBIT", "status": "WORKING", "price": 0.50,
              "orderLegCollection": [{"instrument": {"symbol": _SHORT}},
                                     {"instrument": {"symbol": _LONG}}]},
             _stop_order(2.00)]}]},
        _stop_order(3.00, status="CANCELED"),
        _stop_order(3.00, status="FILLED"),
        _stop_order(None, kind="TRAILING_STOP", symbols=("AAPL  261218C00200000",),
                    stopPriceLinkType="PERCENT", stopPriceOffset=30),
        _stop_order(None, kind="TRAILING_STOP", stopPriceLinkType="TICK", stopPriceOffset=3),
        _stop_order(None),                              # a stop that states nothing
        {"orderType": "LIMIT", "status": "WORKING", "price": 1.0,
         "orderLegCollection": [{"instrument": {"symbol": _SHORT}}]},
        "not an order",
    ]
    assert sa.working_stops(orders) == [
        {"symbols": (_LONG, _SHORT), "price": 2.00, "trail": None},
        {"symbols": ("AAPL  261218C00200000",), "price": None,
         "trail": {"unit": "percent", "offset": 30.0}},
    ]
    assert sa.working_stops(None) == [] and sa.working_stops({"error": "x"}) == []


def test_an_order_is_a_trades_stop_only_when_its_legs_are_the_trades():
    trade = _one(_credit_spread(2.50, 1.0))
    stops = sa.working_stops([_stop_order(2.40), _stop_order(1.90),
                              _stop_order(1.20, symbols=(_SHORT,))])
    # Two orders on the spread: the one the mark reaches first.
    assert sa.order_rule(trade, stops) == {"kind": "order", "source": "schwab", "price": 1.90}
    assert sa.order_rule(trade, sa.working_stops([_stop_order(1.2, symbols=(_SHORT,))])) is None
    assert sa.order_rule(trade, []) is None
    trailing = sa.working_stops([_stop_order(None, kind="TRAILING_STOP",
                                             stopPriceLinkType="VALUE", stopPriceOffset=0.4)])
    assert sa.order_rule(trade, trailing) == {
        "kind": "trailing", "source": "schwab", "unit": "value", "offset": 0.4}


def test_status_lines():
    # credit 1.00, stop 2.00: near from 1.80.
    assert sa.status("credit", 1.79, 2.00, 1.00, 20.0) == "ok"
    assert sa.status("credit", 1.80, 2.00, 1.00, 20.0) == "near"
    assert sa.status("credit", 1.99, 2.00, 1.00, 20.0) == "near"
    assert sa.status("credit", 2.00, 2.00, 1.00, 20.0) == "breached"
    # debit 2.00, stop 1.00: near from 1.20.
    assert sa.status("debit", 1.21, 1.00, 2.00, 20.0) == "ok"
    assert sa.status("debit", 1.20, 1.00, 2.00, 20.0) == "near"
    assert sa.status("debit", 1.00, 1.00, 2.00, 20.0) == "breached"


# ── the decision ─────────────────────────────────────────────────────────────

def _run(marks, *, rule=_FIXED, settings=_SETTINGS, memory=None, day=_DAY, every=5):
    """Feed the 1.00-credit spread's cost to close, one check per ``every``
    seconds; ``(levels sent per check, memory)``. ``None`` is no reading."""
    memory = dict(memory or {})
    sent = []
    for i, cost in enumerate(marks):
        legs = (_credit_spread(None, 1.0) if cost is None
                else _credit_spread(cost + 1.0, 1.0))
        trades = sa.watched_trades(_accounts(legs), ["IRA"], day)
        alerts, memory = sa.step(memory, trades, 1000.0 + i * every, day, settings,
                                 rule if callable(rule) else _by_side(rule))
        sent.append([a["level"] for a in alerts])
    return sent, memory


def test_one_notice_when_close_and_one_when_through_and_no_repeats():
    marks = [1.5] + [1.85] * 6 + [2.10] * 8 + [1.85] * 4 + [2.20] * 6
    sent, _mem = _run(marks)
    flat = [lvl for check in sent for lvl in check]
    assert flat == ["near", "breached"]
    assert sent[4] == ["near"]          # close since check 1; held 15 s at check 4
    assert sent[10] == ["breached"]     # through since check 7; held 15 s at check 10


def test_nothing_is_sent_before_the_condition_has_held():
    sent, _ = _run([1.85, 1.85, 1.85, 1.5, 1.85, 1.85, 1.85, 1.5])
    assert not any(sent)
    sent, _ = _run([1.85], settings={**_SETTINGS, "confirm_sec": 0})
    assert sent == [["near"]]


def test_straight_through_the_stop_sends_the_through_notice_only():
    sent, mem = _run([2.5] * 5 + [1.85] * 6)
    assert [lvl for c in sent for lvl in c] == ["breached"]
    assert set(next(iter(mem.values()))["sent"]) == {"near", "breached"}


def test_no_reading_resets_the_timers_and_is_never_a_breach():
    sent, _ = _run([2.5, 2.5, None, 2.5, 2.5, None, None, None, None])
    assert not any(sent)


def test_a_new_session_may_send_again_and_a_restart_does_not():
    _sent, mem = _run([1.85] * 5)
    again, _ = _run([1.85] * 5, memory=mem)
    assert not any(again)
    # What a restart keeps: the file's fields, the timers gone.
    kept = {k: {f: v for f, v in m.items() if f in ("best", "seen", "sent")}
            for k, m in mem.items()}
    again, _ = _run([1.85] * 5, memory=kept)
    assert not any(again)
    tomorrow, _ = _run([1.85] * 5, memory=mem, day="2026-12-02")
    assert [lvl for c in tomorrow for lvl in c] == ["near"]


def test_a_trailing_stop_tightens_as_the_trade_works():
    # Down to 0.50: the stop is 1.00 and "close" starts at 0.90.
    sent, mem = _run([0.50] * 2 + [0.92] * 5 + [1.05] * 5, rule=_TRAIL)
    assert [lvl for c in sent for lvl in c] == ["near", "breached"]
    assert next(iter(mem.values()))["best"] == pytest.approx(0.50)
    # The same path against the fixed stop at 2.00 is nowhere near it.
    sent, _ = _run([0.50] * 2 + [0.92] * 5 + [1.05] * 5)
    assert not any(sent)


def test_a_trade_with_no_stop_is_never_reported_but_its_best_mark_is_kept():
    sent, mem = _run([0.50] * 3 + [5.0] * 6, rule=lambda trade: None)
    assert not any(sent)
    (m,) = mem.values()
    assert m["best"] == pytest.approx(0.50) and m["sent"] == {}


def test_a_working_order_is_judged_at_its_own_price():
    order = lambda trade: {"kind": "order", "source": "schwab", "price": 1.50}  # noqa: E731
    # Stop 1.50 on a 1.00 credit: close from 1.40.
    sent, _ = _run([1.30] * 4 + [1.45] * 5 + [1.55] * 5, rule=order)
    assert [lvl for c in sent for lvl in c] == ["near", "breached"]


def test_a_trade_missing_from_one_check_keeps_its_memory_for_a_while():
    _sent, mem = _run([1.85] * 5)
    _alerts, mem = sa.step(mem, [], 2000.0, _DAY, _SETTINGS, _by_side(_FIXED))
    assert len(mem) == 1
    again, _ = _run([1.85] * 5, memory=mem)
    assert not any(again)
    _alerts, gone = sa.step(mem, [], 3000.0, "2026-12-09", _SETTINGS, _by_side(_FIXED))
    assert gone == {}


def test_step_does_not_change_the_memory_it_was_given():
    _sent, mem = _run([1.85] * 5)
    before = {k: dict(v) for k, v in mem.items()}
    _run([2.5] * 5, memory=mem)
    assert mem == before


# ── the words ────────────────────────────────────────────────────────────────

def test_the_notice_names_the_trade_its_price_and_its_stop():
    trade = _one(_credit_spread(2.85, 1.0))
    title, lines = sa.message({**trade, "level": "near", "stop": 2.0,
                               "rule": {"kind": "order", "source": "schwab", "price": 2.0}})
    text = title + "\n" + "\n".join(lines)
    assert title == "Close to the stop: SPY Put Credit Spread"
    assert "Trading: SPY 2026-12-18 600.00/595.00 Put Credit Spread, 2 contracts" in text
    assert ("Now 1.85 to buy back. Stop 2.00 (your working stop at Schwab), "
            "opened for a 1.00 credit.") in text
    assert "nothing was sent to Schwab" in text
    title, lines = sa.message({**trade, "level": "breached", "stop": 2.0,
                               "rule": _TRAIL["credit"]})
    assert title.startswith("Stop reached:") and "computed trailing stop, estimated" in lines[1]
    assert sa.stop_words(_FIXED["credit"]) == "computed fixed stop"
    assert "at Schwab, level estimated" in sa.stop_words(
        {"kind": "trailing", "source": "schwab", "unit": "value", "offset": 1})


# ── the cycle ────────────────────────────────────────────────────────────────

def _state(positions, *, proxy_up=True, accounts=True):
    state = PortfolioState()
    state.raw_model = {"holdings": [], "sectors": []}
    if accounts:
        state.raw_model["accounts"] = _accounts(positions)
    state.proxy_up = proxy_up
    return state


@pytest.fixture
def settings(monkeypatch):
    live = {**_SETTINGS, "confirm_sec": 0}
    monkeypatch.setattr(portfolio_config, "stop_alerts", lambda: live)
    return live


def _monitor(tmp_path):
    sent = []
    return sa.Monitor(path=tmp_path / "stop_alerts.json", sender=sent.append), sent


def test_cycle_sends_once_and_remembers_across_a_restart(tmp_path, settings):
    mon, sent = _monitor(tmp_path)
    state = _state(_credit_spread(2.85, 1.0))
    assert [a["level"] for a in mon.cycle(state, _OPEN)] == ["near"]
    assert mon.cycle(state, _OPEN + dt.timedelta(seconds=5)) == []
    assert len(sent) == 1
    fresh, sent2 = _monitor(tmp_path)                 # a restart: the file is read
    assert fresh.cycle(state, _OPEN + dt.timedelta(seconds=10)) == []
    assert sent2 == []
    state = _state(_credit_spread(3.20, 1.0))
    assert [a["level"] for a in fresh.cycle(state, _OPEN + dt.timedelta(seconds=15))] \
        == ["breached"]


def test_cycle_does_nothing_off_session_switched_off_or_with_no_accounts(
        tmp_path, settings):
    mon, sent = _monitor(tmp_path)
    through = _credit_spread(3.20, 1.0)
    assert mon.cycle(_state(through), _CLOSED) == []
    assert mon.cycle(_state(through, proxy_up=False), _OPEN) == []
    assert mon.cycle(_state(through, accounts=False), _OPEN) == []
    settings["enabled"] = False
    assert mon.cycle(_state(through), _OPEN) == []
    assert sent == [] and not (tmp_path / "stop_alerts.json").exists()
    settings["enabled"] = True                        # the partner: it does fire
    assert len(mon.cycle(_state(through), _OPEN)) == 1


def test_cycle_never_raises(tmp_path, settings):
    mon, _sent = _monitor(tmp_path)
    state = _state([])
    state.raw_model["accounts"] = "not a list of accounts"
    assert mon.cycle(state, _OPEN) == []


def test_the_stored_memory_holds_no_timer(tmp_path, settings):
    mon, _sent = _monitor(tmp_path)
    mon.cycle(_state(_credit_spread(2.85, 1.0)), _OPEN)
    stored = sa.load_memory(tmp_path / "stop_alerts.json")
    (mem,) = stored.values()
    assert mem["sent"] == {"near": _DAY} and mem["near_since"] is None
    assert sa.load_memory(tmp_path / "missing.json") == {}


def test_send_is_silent_when_notifications_are_off():
    trade = _one(_credit_spread(2.85, 1.0))
    alert = {**trade, "level": "near", "stop": 2.0, "rule": _FIXED["credit"]}
    assert sa.send(alert, config={"enabled": False}) == []
    assert sa.send(alert, config={"enabled": True}) == []      # no destination set


def test_send_goes_to_the_portfolio_stop_category(monkeypatch):
    from shared.notify import channels
    calls = []
    monkeypatch.setattr(channels, "send_telegram",
                        lambda tok, chat, text: calls.append(("telegram", chat, text)))
    monkeypatch.setattr(channels, "send_discord",
                        lambda hook, embed: calls.append(("discord", hook, embed)))
    cfg = {"enabled": True, "telegram": {"bot_token": "t", "chat_id": 1},
           "discord": {"webhook_url": "https://general"},
           "routes": {"portfolio_stop": {"discord": "https://stops", "telegram_chat_id": 7}}}
    trade = _one(_credit_spread(2.85, 1.0))
    assert sa.send({**trade, "level": "near", "stop": 2.0, "rule": _FIXED["credit"]},
                   config=cfg) == ["telegram", "discord"]
    assert calls[0][:2] == ("telegram", 7) and "Close to the stop" in calls[0][2]
    assert calls[1][1] == "https://stops"


# ── the cycle on Schwab's own orders ─────────────────────────────────────────

class _Data:
    """A data client: two accounts, the orders each was asked for."""

    def __init__(self, orders, fail=()):
        self.orders, self.fail, self.asked = orders, set(fail), []

    def get_accounts(self):
        return [{"hashValue": "HASH-A", "accountNumber": "11112222"},
                {"hashValue": "HASH-B", "accountNumber": "33334444"}]

    def get_orders(self, account_hash, from_time, to_time, timeout=30):
        self.asked.append((account_hash, from_time, to_time))
        if account_hash in self.fail:
            raise RuntimeError("the proxy said no, about " + account_hash)
        return self.orders.get(account_hash, [])


@pytest.fixture
def labels(monkeypatch):
    names = {"11112222": "Trading", "33334444": "Roth IRA"}
    monkeypatch.setattr(sa.compute, "account_label", lambda number, i: names[number])


def test_fetch_stops_reads_each_watched_account_once(labels):
    data = _Data({"HASH-A": [_stop_order(2.0)], "HASH-B": [_stop_order(9.0)]})
    got = sa.fetch_stops(data, ["IRA"], 1_800_000_000, 60)
    assert got == {"Trading": [{"symbols": (_LONG, _SHORT), "price": 2.0, "trail": None}]}
    ((asked, start, end),) = data.asked                # the IRA was not asked for
    assert asked == "HASH-A"
    # 60 days back from 2027-01-15 08:00 UTC, one day ahead.
    assert (start, end) == ("2026-11-16T08:00:00.000Z", "2027-01-16T08:00:00.000Z")
    assert set(sa.fetch_stops(data, [], 1_800_000_000, 60)) == {"Trading", "Roth IRA"}


def test_an_account_whose_orders_cannot_be_read_is_left_out_and_not_logged_by_hash(
        labels, caplog):
    data = _Data({}, fail=["HASH-A"])
    with caplog.at_level("WARNING"):
        assert sa.fetch_stops(data, ["IRA"], 1_800_000_000, 60) == {}
    assert "HASH-A" not in caplog.text and "RuntimeError" in caplog.text


def test_a_failed_orders_read_forgets_the_account_list(labels):
    """A hash Schwab no longer knows must not be asked about for an hour
    (audit API-07: the list is now reused)."""
    data = _Data({}, fail=["HASH-A"])
    forgot = []
    data.forget_accounts = lambda: forgot.append(1)
    sa.fetch_stops(data, ["IRA"], 1_800_000_000, 60)
    assert forgot == [1]
    ok = _Data({"HASH-A": []})
    ok.forget_accounts = lambda: forgot.append(2)
    sa.fetch_stops(ok, ["IRA"], 1_800_000_000, 60)
    assert forgot == [1]


def _book(data, clock):
    return sa.OrderBook(make_data=lambda: data, clock=lambda: clock[0])


def test_the_order_book_rereads_on_its_interval_and_goes_stale(labels):
    data, clock = _Data({"HASH-A": [_stop_order(2.0)]}), [100.0]
    book = _book(data, clock)
    assert book.stops("Trading", _SETTINGS) is None            # never read: unknown
    book.refresh(_SETTINGS, 1_800_000_000)
    assert len(book.stops("Trading", _SETTINGS)) == 1
    clock[0] += 59
    book.refresh(_SETTINGS, 1_800_000_000)
    assert len(data.asked) == 1
    clock[0] += 1
    data.orders = {"HASH-A": []}                               # the stop was cancelled
    book.refresh(_SETTINGS, 1_800_000_000)
    assert len(data.asked) == 2 and book.stops("Trading", _SETTINGS) == []
    # Schwab stops answering: the last read is trusted for five intervals.
    data.fail = {"HASH-A"}
    clock[0] += 300
    book.refresh(_SETTINGS, 1_800_000_000)
    assert book.stops("Trading", _SETTINGS) == []
    clock[0] += 1
    assert book.stops("Trading", _SETTINGS) is None


def test_the_order_book_survives_an_unreadable_account_list(labels):
    class _Down(_Data):
        def get_accounts(self):
            raise RuntimeError("down")
    book = _book(_Down({}), [0.0])
    book.refresh(_SETTINGS, 1_800_000_000)
    assert book.stops("Trading", _SETTINGS) is None


def _schwab_monitor(tmp_path, data, clock):
    sent = []
    mon = sa.Monitor(path=tmp_path / "stop_alerts.json", sender=sent.append,
                     orders=_book(data, clock))
    return mon, sent


def test_cycle_judges_a_trade_against_its_working_stop_at_schwab(
        tmp_path, settings, labels):
    settings.update(stop="schwab", fallback="none")
    data, clock = _Data({"HASH-A": [_stop_order(1.50)]}), [0.0]
    mon, sent = _schwab_monitor(tmp_path, data, clock)
    # 1.45 to close: nowhere near the computed 2.00, close to the order's 1.50.
    (alert,) = mon.cycle(_state(_credit_spread(2.45, 1.0)), _OPEN)
    assert (alert["level"], alert["stop"], alert["rule"]["source"]) == ("near", 1.50, "schwab")
    (alert,) = mon.cycle(_state(_credit_spread(2.60, 1.0)), _OPEN + dt.timedelta(seconds=5))
    assert alert["level"] == "breached"
    assert "HASH" not in (tmp_path / "stop_alerts.json").read_text()
    assert "HASH" not in repr(sent) and "1111" not in repr(sent)


def test_cycle_with_no_working_stop_says_nothing_unless_a_fallback_is_set(
        tmp_path, settings, labels):
    settings.update(stop="schwab", fallback="none")
    through = _state(_credit_spread(3.20, 1.0))          # 2.20: through the computed 2.00
    mon, sent = _schwab_monitor(tmp_path, _Data({}), [0.0])
    assert mon.cycle(through, _OPEN) == []
    settings["fallback"] = "fixed"
    (alert,) = mon.cycle(through, _OPEN + dt.timedelta(seconds=5))
    assert alert["level"] == "breached" and alert["rule"]["source"] == "computed"


def test_cycle_does_not_fall_back_while_the_orders_are_unknown(
        tmp_path, settings, labels):
    settings.update(stop="schwab", fallback="fixed")
    mon, sent = _schwab_monitor(tmp_path, _Data({}, fail=["HASH-A"]), [0.0])
    assert mon.cycle(_state(_credit_spread(3.20, 1.0)), _OPEN) == []
    assert sent == []


def test_a_computed_stop_setting_reads_no_orders(tmp_path, settings, labels):
    data = _Data({})
    mon, _sent = _schwab_monitor(tmp_path, data, [0.0])
    assert len(mon.cycle(_state(_credit_spread(3.20, 1.0)), _OPEN)) == 1
    assert data.asked == []
