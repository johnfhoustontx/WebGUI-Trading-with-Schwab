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
        {"symbols": (_LONG, _SHORT), "price": 2.00, "trail": None, "contracts": 2.0},
        {"symbols": ("AAPL  261218C00200000",), "price": None,
         "trail": {"unit": "percent", "offset": 30.0}, "contracts": 2.0},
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


def test_fetch_orders_reads_each_watched_account_once(labels):
    data = _Data({"HASH-A": [_stop_order(2.0)], "HASH-B": [_stop_order(9.0)]})
    got = sa.fetch_orders(data, ["IRA"], 1_800_000_000, 60)
    assert got == {"Trading": {
        "stops": [{"symbols": (_LONG, _SHORT), "price": 2.0, "trail": None,
                        "contracts": 2.0}], "fills": [],
        "pairs": [{"symbols": (_LONG, _SHORT), "contracts": 2.0}],
        "limits": []}}
    ((asked, start, end),) = data.asked                # the IRA was not asked for
    assert asked == "HASH-A"
    # 60 days back from 2027-01-15 08:00 UTC, one day ahead.
    assert (start, end) == ("2026-11-16T08:00:00.000Z", "2027-01-16T08:00:00.000Z")
    assert set(sa.fetch_orders(data, [], 1_800_000_000, 60)) == {"Trading", "Roth IRA"}


def test_an_account_whose_orders_cannot_be_read_is_unknown_and_not_logged_by_hash(
        labels, caplog):
    data = _Data({}, fail=["HASH-A"])
    with caplog.at_level("WARNING"):
        # None, not "no orders": the book must not take it for an empty list.
        assert sa.fetch_orders(data, ["IRA"], 1_800_000_000, 60) == {"Trading": None}
    assert "HASH-A" not in caplog.text and "RuntimeError" in caplog.text


def test_a_failed_orders_read_forgets_the_account_list(labels):
    """A hash Schwab no longer knows must not be asked about for an hour
    (audit API-07: the list is now reused)."""
    data = _Data({}, fail=["HASH-A"])
    forgot = []
    data.forget_accounts = lambda: forgot.append(1)
    sa.fetch_orders(data, ["IRA"], 1_800_000_000, 60)
    assert forgot == [1]
    ok = _Data({"HASH-A": []})
    ok.forget_accounts = lambda: forgot.append(2)
    sa.fetch_orders(ok, ["IRA"], 1_800_000_000, 60)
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


# ── a trailing stop's own level (2026-11-30: 7.80 shown against a real 8.25) ──

def _trailing_order(level, percent=50, **more):
    """As Schwab returned one: the live level in ``activationPrice`` and no
    ``stopPrice``, under an OCO, waiting for its condition."""
    return {"orderStrategyType": "OCO", "childOrderStrategies": [_stop_order(
        None, kind="TRAILING_STOP", status="AWAITING_STOP_CONDITION",
        stopPriceLinkBasis="MARK", stopPriceLinkType="PERCENT",
        stopPriceOffset=percent, activationPrice=level, **more)]}


def test_a_trailing_orders_level_is_its_activation_price():
    (stop,) = sa.working_stops([_trailing_order(8.25)])
    assert stop["price"] == 8.25 and stop["trail"] == {"unit": "percent", "offset": 50.0}
    # On any other order an activation price is not a stop level.
    limit = {"orderType": "LIMIT", "status": "WORKING", "activationPrice": 3.0,
             "orderLegCollection": [{"instrument": {"symbol": _SHORT}}]}
    assert sa.working_stops([limit, _stop_order(None, activationPrice=3.0)]) == []


def test_a_stated_trailing_level_is_measured_from_the_mark_it_trails():
    """The stop of a trade well in profit can sit ON the opening price, where
    "close to it" measured from the opening price would never be true."""
    trade = {"side": "debit", "symbols": (_LONG, _SHORT)}
    rule = sa.order_rule(trade, sa.working_stops([_trailing_order(2.00)]))
    assert sa.stop_level("debit", 2.00, 3.10, rule) == (2.00, pytest.approx(4.00))
    by_value = {"kind": "order", "source": "schwab", "price": 1.10,
                "trail": {"unit": "value", "offset": 0.50}}
    assert sa.stop_level("credit", 1.00, 0.90, by_value) == (1.10, pytest.approx(0.60))
    assert sa.stop_words(rule) == "your trailing stop at Schwab"


def test_cycle_judges_a_trailing_stop_at_schwabs_level_not_an_estimate(
        tmp_path, settings, labels):
    settings.update(stop="schwab", fallback="none")
    data = _Data({"HASH-A": [_trailing_order(1.60, percent=50)]})
    mon, sent = _schwab_monitor(tmp_path, data, [0.0])
    # An estimate from the best mark seen (1.00) would put the stop at 1.50,
    # and 1.52 to close would be "through" it. Schwab's own level is 1.60.
    (alert,) = mon.cycle(_state(_credit_spread(2.52, 1.0)), _OPEN)
    assert (alert["level"], alert["stop"]) == ("near", 1.60)


# ── a filled order ends the trade ────────────────────────────────────────────

def _filled(when, *, kind="TRAILING_STOP", quantity=2, **more):
    return _stop_order(None, kind=kind, status="FILLED", quantity=quantity,
                       filledQuantity=quantity, activationPrice=1.60,
                       closeTime=when.astimezone(dt.timezone.utc).strftime(
                           "%Y-%m-%dT%H:%M:%S+0000"), **more)


def _held(positions, read_at=_OPEN):
    state = _state(positions)
    state.positions_at = read_at.timestamp()
    return state


def _sec(n):
    return _OPEN + dt.timedelta(seconds=n)


_THROUGH = _credit_spread(3.20, 1.0)           # 2.20: through the computed 2.00


def test_closing_fills_are_the_filled_orders_that_close():
    opening = _filled(_OPEN, kind="NET_CREDIT")
    for leg in opening["orderLegCollection"]:
        leg["instruction"] = leg["instruction"].replace("_CLOSE", "_OPEN")
    undated = {**_filled(_OPEN), "closeTime": None}
    got = sa.closing_fills([
        {"orderStrategyType": "OCO", "childOrderStrategies": [_filled(_OPEN)]},
        _filled(_OPEN, kind="NET_DEBIT", quantity=1), opening, undated,
        _stop_order(2.0), "not an order"])
    assert [(f["symbols"], f["contracts"], f["at"], f["stop"]) for f in got] == [
        ((_LONG, _SHORT), 2.0, _OPEN.timestamp(), True),
        ((_LONG, _SHORT), 1.0, _OPEN.timestamp(), False)]
    assert sa.closing_fills(None) == []


def test_a_sold_trade_still_listed_is_not_judged_on_the_computed_stop(
        tmp_path, settings, labels):
    """2026-11-30: two trades got "close to the stop" after they were sold."""
    settings.update(stop="schwab", fallback="fixed")
    data = _Data({"HASH-A": [_filled(_sec(5), kind="NET_DEBIT")]})
    mon, sent = _schwab_monitor(tmp_path, data, [0.0])
    state = _held(_THROUGH)
    assert mon.cycle(state, _sec(10)) == [] and sent == []
    trade = sa.watched_trades(state.raw_model["accounts"], ["IRA"], _DAY)[0]
    assert mon.ended(trade)
    # The partners: part of the trade sold, or sold BEFORE the positions that
    # still hold these contracts were read (opened again), leaves it open.
    for order, read_at in ((_filled(_sec(5), kind="NET_DEBIT", quantity=1), _OPEN),
                           (_filled(_sec(-600), kind="NET_DEBIT"), _OPEN)):
        mon, sent = _schwab_monitor(tmp_path / "p", _Data({"HASH-A": [order]}), [0.0])
        (tmp_path / "p" / "stop_alerts.json").unlink(missing_ok=True)
        assert [a["level"] for a in mon.cycle(_held(_THROUGH, read_at), _sec(10))] \
            == ["breached"]


def test_a_filled_stop_is_told_once_whether_or_not_the_trade_is_still_listed(
        tmp_path, settings, labels):
    settings.update(stop="schwab", fallback="fixed")
    quiet = _credit_spread(2.20, 1.0)
    for listed in (True, False):
        path = tmp_path / str(listed)
        data, clock = _Data({"HASH-A": [_trailing_order(1.60)]}), [0.0]
        mon, sent = _schwab_monitor(path, data, clock)
        assert mon.cycle(_held(quiet), _sec(0)) == []
        data.orders = {"HASH-A": [_filled(_sec(30))]}
        clock[0] += 60
        after = _held(quiet if listed else [], _sec(0) if listed else _sec(50))
        (alert,) = mon.cycle(after, _sec(60))
        assert alert["level"] == "filled"
        title, lines = sa.message(alert)
        assert title == "Stop filled: SPY Put Credit Spread"
        assert "filled at 10:00:30 Central" in lines[1]
        assert mon.cycle(after, _sec(65)) == []
        fresh, _ = _schwab_monitor(path, data, [0.0])          # a restart
        assert fresh.cycle(after, _sec(70)) == []


def test_a_target_that_filled_ends_the_trade_without_a_stop_notice(
        tmp_path, settings, labels):
    settings.update(stop="schwab", fallback="fixed")
    data = _Data({"HASH-A": [_filled(_sec(5), kind="NET_DEBIT")]})
    mon, sent = _schwab_monitor(tmp_path, data, [0.0])
    mon.cycle(_held(_credit_spread(1.40, 1.0)), _sec(10))
    assert sent == []


def test_the_orders_are_read_again_before_a_notice_goes_out(tmp_path, settings, labels):
    """Sold since the last read: the stop it was judged on is already gone."""
    settings.update(stop="schwab", fallback="fixed")
    data, clock = _Data({"HASH-A": [_stop_order(2.0)]}), [0.0]
    mon, sent = _schwab_monitor(tmp_path, data, clock)
    assert mon.cycle(_held(_credit_spread(2.20, 1.0)), _sec(0)) == []
    data.orders = {"HASH-A": [_filled(_sec(3), kind="NET_DEBIT")]}
    clock[0] += 5                                   # far short of orders_sec
    assert mon.cycle(_held(_THROUGH), _sec(5)) == [] and len(data.asked) == 2
    assert next(iter(mon._memory.values()))["sent"] == {}


def test_a_failed_read_is_tried_again_at_the_next_check_once(labels):
    """The first read of 2026-11-30 timed out and a minute went unjudged."""
    data, clock = _Data({"HASH-A": [_stop_order(2.0)]}, fail=["HASH-A"]), [100.0]
    book = _book(data, clock)
    for expected in (1, 2, 2, 2):
        book.refresh(_SETTINGS, 1_800_000_000)
        assert len(data.asked) == expected
        clock[0] += 5
    data.fail = set()
    clock[0] += 60
    book.refresh(_SETTINGS, 1_800_000_000)
    assert len(book.stops("Trading", _SETTINGS)) == 1


# ── after the close ──────────────────────────────────────────────────────────

def test_after_the_close_a_trades_stop_is_still_the_one_at_schwab(
        tmp_path, settings, labels):
    settings.update(stop="schwab", fallback="fixed")
    data, clock = _Data({"HASH-A": [_trailing_order(1.60)]}), [0.0]
    mon, sent = _schwab_monitor(tmp_path, data, clock)
    state = _held(_credit_spread(2.20, 1.0))
    trade = sa.watched_trades(state.raw_model["accounts"], ["IRA"], _DAY)[0]
    mon.cycle(state, _OPEN)
    evening = _CLOSED
    for _ in range(3):
        clock[0] += 1800
        evening += dt.timedelta(seconds=1800)
        assert mon.cycle(state, evening) == []
        stop, rule = mon.stop_of(trade, settings)
        assert (stop, rule["source"]) == (1.60, "schwab")
    asked = len(data.asked)
    clock[0] += 5
    mon.cycle(state, evening)
    assert len(data.asked) == asked                 # not once a minute all night
    # A service started in the evening reads them too, and judges nothing.
    late, late_sent = _schwab_monitor(tmp_path / "late", data, [0.0])
    assert late.cycle(_held(_THROUGH), _CLOSED) == [] and late_sent == []
    assert late.stop_of(trade, settings)[1]["source"] == "schwab"


def test_a_read_from_before_the_open_is_too_old_to_judge_on(tmp_path, settings, labels):
    settings.update(stop="schwab", fallback="fixed")
    data, clock = _Data({"HASH-A": [_stop_order(2.0)]}), [0.0]
    mon, sent = _schwab_monitor(tmp_path, data, clock)
    before = _OPEN.replace(hour=7, minute=45)
    mon.cycle(_held(_THROUGH, before), before)
    data.fail = {"HASH-A"}
    clock[0] += 2760
    assert mon.cycle(_held(_THROUGH), _OPEN.replace(hour=8, minute=31)) == []


def test_a_stop_filled_in_the_last_minute_is_told_at_the_close(
        tmp_path, settings, labels):
    settings.update(stop="schwab", fallback="fixed")
    last = _OPEN.replace(hour=14, minute=59, second=30)
    data, clock = _Data({"HASH-A": [_trailing_order(1.60)]}), [0.0]
    mon, sent = _schwab_monitor(tmp_path, data, clock)
    state = _held(_credit_spread(2.20, 1.0), last)
    mon.cycle(state, last)
    data.orders = {"HASH-A": [_filled(last + dt.timedelta(seconds=20))]}
    clock[0] += 35
    (alert,) = mon.cycle(state, last + dt.timedelta(seconds=35))
    assert alert["level"] == "filled"


# ── which legs were ordered together ─────────────────────────────────────────

def _occ(strike):
    return f"SPY   261218P{int(strike * 1000):08d}"


def _order(sell, buy, *, action="CLOSE", status="PENDING_ACTIVATION", quantity=1, at=None):
    return {"orderType": "NET_CREDIT", "status": status, "quantity": quantity,
            "closeTime": at, "orderLegCollection": [
                {"instruction": f"SELL_TO_{action}", "quantity": quantity,
                 "instrument": {"symbol": _occ(sell)}},
                {"instruction": f"BUY_TO_{action}", "quantity": quantity,
                 "instrument": {"symbol": _occ(buy)}}]}


def test_ordered_pairs_reads_working_closes_then_the_newest_opens():
    opened = {"action": "OPEN", "status": "FILLED"}
    orders = [
        _order(610, 600, at="2026-11-01T15:00:00+0000", **opened),
        _order(620, 605, at="2026-11-05T15:00:00+0000", quantity=2, **opened),
        _order(620, 605, at="2026-11-06T15:00:00+0000", quantity=3, **opened),
        # a target and a stop on one spread are one pair, not two
        {"orderStrategyType": "OCO", "childOrderStrategies": [
            _order(595, 600), _stop_order(2.0, symbols=(_occ(595), _occ(600)))]},
        _order(1, 2, status="CANCELED"), _order(3, 4, status="FILLED"),
        _stop_order(2.0, symbols=(_SHORT,)), "not an order"]
    assert [(p["symbols"], p["contracts"]) for p in sa.ordered_pairs(orders)] == [
        ((_occ(595), _occ(600)), 2.0), ((_occ(605), _occ(620)), 5.0),
        ((_occ(600), _occ(610)), 1.0)]
    assert sa.ordered_pairs(None) == []


def test_a_stop_on_a_spread_that_shares_its_strikes_range_finds_its_trade(
        tmp_path, settings, labels):
    settings.update(stop="schwab", fallback="fixed")
    legs = [_leg(639, 1, 11.41, 9.00), _leg(618, -1, 4.07, 2.50),
            _leg(651, 1, 13.24, 12.00), _leg(632, -1, 5.24, 4.50)]
    stop = _trailing_order(6.40)
    stop["childOrderStrategies"][0]["orderLegCollection"] = _order(639, 618)["orderLegCollection"]
    mon, sent = _schwab_monitor(tmp_path, _Data({"HASH-A": [stop]}), [0.0])
    state = _held(legs)
    # 639/618 is worth 6.50: close to its own stop at 6.40.
    (alert,) = mon.cycle(state, _OPEN)
    assert (alert["strikes"], alert["level"], alert["stop"]) == ("618.00/639.00", "near", 6.40)
    assert state.dirty                              # the page is redrawn with the new pairs
    # Positions read again arrive without the orders' pairs: put back at once.
    rebuilt = mon.with_pairs({"accounts": _accounts(legs)})
    assert {t["strikes"] for t in sa.watched_trades(rebuilt["accounts"], [], _DAY)} == {
        "618.00/639.00", "632.00/651.00"}
    assert "pairs" not in legs[0]                   # what it was given is not changed
    state.dirty = False
    mon.cycle(state, _sec(5))
    assert not state.dirty


# ── a stop not live yet, and a stop on part of a trade (2026-12-14 check) ────

def _opener(status, *children):
    """An opening order with its exits under it, as Schwab nests a TRIGGER."""
    return {"orderType": "NET_DEBIT", "status": status, "orderStrategyType": "TRIGGER",
            "orderLegCollection": [
                {"instruction": "BUY_TO_OPEN", "quantity": 2,
                 "instrument": {"symbol": _LONG}},
                {"instruction": "SELL_TO_OPEN", "quantity": 2,
                 "instrument": {"symbol": _SHORT}}],
            "childOrderStrategies": [{"orderStrategyType": "OCO",
                                      "childOrderStrategies": list(children)}]}


@pytest.mark.parametrize("status", ["WORKING", "PENDING_ACTIVATION", "QUEUED", "ACCEPTED"])
def test_the_stop_of_an_opening_order_that_has_not_filled_is_not_live(status):
    """Adding to a position: the new lot's stop waits on its opening order, so
    it must not become the stop of the contracts already held."""
    waiting = _stop_order(1.50, status="AWAITING_PARENT_ORDER")
    assert sa.working_stops([_opener(status, waiting)]) == []
    # Once the opening order fills, the same stop is live.
    assert [s["price"] for s in sa.working_stops([_opener("FILLED", _stop_order(1.50))])] \
        == [1.50]


def test_a_stop_awaiting_its_parent_is_not_live_wherever_it_sits():
    assert sa.working_stops([_stop_order(1.50, status="AWAITING_PARENT_ORDER")]) == []


def test_a_stop_records_how_many_contracts_it_covers():
    (stop,) = sa.working_stops([_stop_order(1.50)])
    assert stop["contracts"] == 2.0                      # from its legs
    (stop,) = sa.working_stops([_stop_order(1.50, quantity=5)])
    assert stop["contracts"] == 5.0                      # the order's own count wins


def test_a_stop_on_part_of_a_trade_says_how_much_it_covers():
    trade = _one(_credit_spread(2.50, 1.0, qty=5))
    rule = sa.order_rule(trade, sa.working_stops([_stop_order(1.90)]))    # covers 2
    assert rule == {"kind": "order", "source": "schwab", "price": 1.90,
                    "covers": 2.0, "of": 5.0}
    assert sa.stop_words(rule) == "your working stop at Schwab, on 2 of 5 contracts"
    trailing = sa.order_rule(trade, sa.working_stops([_trailing_order(2.00)]))
    assert sa.stop_words(trailing) == "your trailing stop at Schwab, on 2 of 5 contracts"
    # A stop covering the whole trade, or saying nothing of its size, says nothing.
    whole = sa.order_rule(trade, sa.working_stops([_stop_order(1.90, quantity=5)]))
    assert "covers" not in whole and sa.stop_words(whole) == "your working stop at Schwab"
    unsized = sa.working_stops([_stop_order(1.90)])
    unsized[0]["contracts"] = None
    assert "covers" not in sa.order_rule(trade, unsized)


def test_a_stop_notice_on_part_of_a_trade_says_so():
    trade = _one(_credit_spread(2.50, 1.0, qty=5))
    rule = sa.order_rule(trade, sa.working_stops([_stop_order(1.90)]))
    _title, lines = sa.message({**trade, "level": "near", "stop": 1.90, "rule": rule})
    assert "(your working stop at Schwab, on 2 of 5 contracts)" in lines[1]


# ── the take-profit, the other half of the exits (2026-12-19) ────────────────

def _limit_order(price=0.50, *, status="WORKING", kind="NET_DEBIT", action="CLOSE",
                 symbols=(_SHORT, _LONG)):
    return {"orderType": kind, "status": status, "orderStrategyType": "SINGLE",
            "price": price,
            "orderLegCollection": [
                {"instruction": ("BUY_TO_" if s == _SHORT else "SELL_TO_") + action,
                 "quantity": 2, "instrument": {"assetType": "OPTION", "symbol": s}}
                for s in symbols]}


def test_working_limits_finds_a_closing_take_profit():
    (got,) = sa.working_limits([_limit_order(0.50)])
    assert got == {"symbols": (_LONG, _SHORT), "price": 0.50}
    assert sa.working_limits([_limit_order(kind="LIMIT", symbols=(_SHORT,))])[0]["symbols"] \
        == (_SHORT,)


@pytest.mark.parametrize("order", [
    _limit_order(status="FILLED"),                     # done
    _limit_order(status="CANCELED"),
    _limit_order(status="AWAITING_PARENT_ORDER"),      # not live yet
    _limit_order(action="OPEN"),                       # adds to the position
    _limit_order(kind="MARKET"),
    _stop_order(2.0),                                  # a stop is no take-profit
])
def test_working_limits_leaves_out_what_is_no_working_take_profit(order):
    assert sa.working_limits([order]) == []


def test_a_take_profit_under_an_unfilled_opening_order_is_not_live():
    opening = {"orderStrategyType": "TRIGGER", "status": "WORKING", "orderType": "NET_CREDIT",
               "orderLegCollection": [], "childOrderStrategies": [_limit_order()]}
    assert sa.working_limits([opening]) == []
    assert len(sa.working_limits([{**opening, "status": "FILLED"}])) == 1


def test_a_bracket_under_a_filled_opening_order_has_both_exits():
    oco = {"orderStrategyType": "OCO", "childOrderStrategies": [
        _limit_order(0.50), _stop_order(2.00, status="AWAITING_STOP_CONDITION")]}
    filled = {"orderStrategyType": "TRIGGER", "status": "FILLED", "orderType": "NET_CREDIT",
              "orderLegCollection": [], "childOrderStrategies": [oco]}
    assert len(sa.working_limits([filled])) == 1
    assert len(sa.working_stops([filled])) == 1


def test_exits_of_says_which_exits_a_trade_has(tmp_path, settings, labels):
    settings.update(stop="schwab", fallback="none")
    (trade,) = sa.watched_trades(_accounts(_credit_spread(2.0, 1.0)), [], _DAY)
    for orders, want in (([], {"stop": False, "limit": False}),
                         ([_stop_order(2.0)], {"stop": True, "limit": False}),
                         ([_limit_order()], {"stop": False, "limit": True}),
                         ([_stop_order(2.0), _limit_order()], {"stop": True, "limit": True}),
                         # another trade's take-profit is not this one's
                         ([_limit_order(symbols=(_SHORT,))], {"stop": False, "limit": False})):
        clock = [0.0]
        mon, _sent = _schwab_monitor(tmp_path, _Data({"HASH-A": orders}), clock)
        mon._orders.refresh(settings, 1_800_000_000)
        assert mon.exits_of(trade, settings) == want, orders


def test_exits_of_is_unknown_while_the_orders_are_unread(tmp_path, settings, labels):
    settings.update(stop="schwab", fallback="none")
    (trade,) = sa.watched_trades(_accounts(_credit_spread(2.0, 1.0)), [], _DAY)
    mon, _sent = _schwab_monitor(tmp_path, _Data({}, fail=["HASH-A"]), [0.0])
    assert mon.exits_of(trade, settings) is None          # never read
    mon._orders.refresh(settings, 1_800_000_000)
    assert mon.exits_of(trade, settings) is None          # the read failed
    settings["stop"] = "fixed"
    assert mon.exits_of(trade, settings) is None          # orders not read at all


# ── a ratio backspread: one trade, and its value can change sign ─────────────

def _backspread(mark_short, mark_long):
    """Sold one 600 put at 5.00, bought two 590 puts at 2.00: a 1.00 credit."""
    return [_leg(600, -1, 5.00, mark_short), _leg(590, 2, 2.00, mark_long)]


def _watch_one(positions):
    (trade,) = sa.watched_trades(_accounts(positions), ["IRA"], _DAY)
    return trade


def test_a_backspread_is_one_trade_and_takes_the_whole_trades_stop():
    trade = _watch_one(_backspread(5.50, 2.00))
    assert (trade["side"], trade["label"]) == ("credit", "Put Backspread")
    assert trade["entry"] == pytest.approx(1.00)
    assert trade["mark"] == pytest.approx(1.50)
    order = _stop_order(2.50, symbols=("SPY   261218P00600000", "SPY   261218P00590000"),
                        quantity=1)
    rule = sa.order_rule(trade, sa.working_stops([order]))
    assert rule == {"kind": "order", "source": "schwab", "price": 2.50}


def test_a_backspread_that_pays_to_close_is_priced_not_missing():
    trade = _watch_one(_backspread(12.00, 8.00))
    assert trade["mark"] == pytest.approx(-4.00)
    # a credit spread at or below zero is still a bad quote
    assert _watch_one(_credit_spread(1.0, 1.5))["mark"] is None


def test_a_trail_from_a_best_mark_below_zero_sits_above_it():
    stop, best = sa.stop_level("credit", 1.0, -4.0, _TRAIL["credit"])
    assert best == -4.0 and stop == pytest.approx(0.0)


def test_the_words_for_a_mark_on_the_other_side_of_zero():
    assert sa.now_words("credit", 1.5) == "Now 1.50 to buy back"
    assert sa.now_words("credit", -4.0) == "Now pays 4.00 to close"
    assert sa.now_words("debit", 1.5) == "Now 1.50 to sell"
    assert sa.now_words("debit", -0.4) == "Now costs 0.40 to close"
