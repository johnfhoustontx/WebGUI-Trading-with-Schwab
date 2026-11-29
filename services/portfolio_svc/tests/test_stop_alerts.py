"""The stop monitor: which trades are watched, where the stop is, and that a
notice goes out once when the mark is close and once when it is through."""
import datetime as dt

import pytest

from services.portfolio_svc import stop_alerts as sa
from services.portfolio_svc.state import PortfolioState
from shared import market_calendar as mc
from shared import portfolio_config

_SETTINGS = {"enabled": True, "skip": ["IRA"], "stop": "fixed", "near_pct": 20.0,
             "interval_sec": 5, "confirm_sec": 15}
_TOS = {"stop_type": "trailing",
        "credit": {"stop_pct": 100.0, "trail_pct": 100.0, "target_pct": 50.0},
        "debit": {"stop_pct": 50.0, "trail_pct": 50.0, "target_pct": 70.0}}
_FIXED = {"kind": "fixed", "credit": 100.0, "debit": 50.0}
_TRAIL = {"kind": "trailing", "credit": 100.0, "debit": 50.0}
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

def test_the_rule_follows_thinkorswim_unless_told():
    assert sa.stop_rule({**_SETTINGS, "stop": "thinkorswim"}, _TOS) == _TRAIL
    assert sa.stop_rule({**_SETTINGS, "stop": "fixed"}, _TOS) == _FIXED
    tos = {**_TOS, "stop_type": "fixed", "credit": {**_TOS["credit"], "stop_pct": 150.0}}
    assert sa.stop_rule({**_SETTINGS, "stop": "thinkorswim"}, tos)["credit"] == 150.0


def test_fixed_stop_levels():
    assert sa.stop_level("credit", 1.00, 0.40, _FIXED) == (pytest.approx(2.00), 1.00)
    assert sa.stop_level("debit", 2.00, 3.00, _FIXED) == (pytest.approx(1.00), 2.00)


def test_trailing_stop_follows_the_best_mark():
    assert sa.best_mark("credit", 1.00, 0.60, None) == 0.60
    assert sa.best_mark("credit", 1.00, 0.90, 0.60) == 0.60       # never gives back
    assert sa.best_mark("credit", 1.00, 1.50, None) == 1.00       # never worse than the entry
    assert sa.best_mark("debit", 2.00, 3.00, 2.50) == 3.00
    assert sa.best_mark("debit", 2.00, None, None) == 2.00
    assert sa.stop_level("credit", 1.00, 0.60, _TRAIL) == (pytest.approx(1.20), 0.60)
    assert sa.stop_level("debit", 2.00, 3.00, _TRAIL) == (pytest.approx(1.50), 3.00)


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
        alerts, memory = sa.step(memory, trades, 1000.0 + i * every, day, settings, rule)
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


def test_a_trade_missing_from_one_check_keeps_its_memory_for_a_while():
    _sent, mem = _run([1.85] * 5)
    _alerts, mem = sa.step(mem, [], 2000.0, _DAY, _SETTINGS, _FIXED)
    assert len(mem) == 1
    again, _ = _run([1.85] * 5, memory=mem)
    assert not any(again)
    _alerts, gone = sa.step(mem, [], 3000.0, "2026-12-09", _SETTINGS, _FIXED)
    assert gone == {}


def test_step_does_not_change_the_memory_it_was_given():
    _sent, mem = _run([1.85] * 5)
    before = {k: dict(v) for k, v in mem.items()}
    _run([2.5] * 5, memory=mem)
    assert mem == before


# ── the words ────────────────────────────────────────────────────────────────

def test_the_notice_names_the_trade_its_price_and_its_stop():
    trade = _one(_credit_spread(2.85, 1.0))
    title, lines = sa.message({**trade, "level": "near", "stop": 2.0, "rule": "fixed"})
    text = title + "\n" + "\n".join(lines)
    assert title == "Close to the stop: SPY Put Credit Spread"
    assert "Trading: SPY 2026-12-18 600.00/595.00 Put Credit Spread, 2 contracts" in text
    assert "Now 1.85 to buy back. Stop 2.00 (fixed stop), opened for a 1.00 credit." in text
    assert "nothing was sent to Schwab" in text
    title, lines = sa.message({**trade, "level": "breached", "stop": 2.0, "rule": "trailing"})
    assert title.startswith("Stop reached:") and "trailing stop, estimated" in lines[1]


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
    alert = {**trade, "level": "near", "stop": 2.0, "rule": "fixed"}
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
    assert sa.send({**trade, "level": "near", "stop": 2.0, "rule": "fixed"},
                   config=cfg) == ["telegram", "discord"]
    assert calls[0][:2] == ("telegram", 7) and "Close to the stop" in calls[0][2]
    assert calls[1][1] == "https://stops"
