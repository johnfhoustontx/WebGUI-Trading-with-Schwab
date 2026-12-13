"""A push when a trade's progress verdict changes: once per change, after it
has held, never on first sight and never twice for one verdict in a session."""
import datetime as dt

import pytest

from services.portfolio_svc import progress as pg
from services.portfolio_svc.state import PortfolioState
from shared import market_calendar as mc
from shared import portfolio_config

_SETTINGS = {"enabled": True, "near_target_pct": 80.0, "flat_pct": 10.0,
             "at_risk_pct": 50.0, "late_dte": 2, "notify": True,
             "notify_verdicts": ["Target reached", "Near target", "Behind", "At risk"],
             "notify_hold_sec": 60}
_TOS = {"stop_type": "fixed",
        "credit": {"stop_pct": 100.0, "trail_pct": 100.0, "target_pct": 50.0},
        "debit": {"stop_pct": 50.0, "trail_pct": 50.0, "target_pct": 70.0}}
_DAY = "2026-12-01"
_OPEN = dt.datetime(2026, 12, 1, 10, 0, tzinfo=mc.CT)
_CLOSED = dt.datetime(2026, 12, 1, 18, 0, tzinfo=mc.CT)
_TRADE = {"key": "Trading|SPY|x", "account": "Trading", "underlying": "SPY",
          "expiry": "2026-12-18", "label": "Put Credit Spread",
          "strikes": "600.00/595.00", "contracts": 2.0}


def _reading(verdict):
    return {"trade": _TRADE, "verdict": verdict, "tone": pg.VERDICTS[verdict],
            "detail": f"the sentence for {verdict}"}


def _run(verdicts, *, memory=None, day=_DAY, every=30, settings=_SETTINGS, start=1000.0):
    """One check per ``every`` seconds; ``(what was pushed per check, memory)``."""
    memory, sent = dict(memory or {}), []
    for i, v in enumerate(verdicts):
        alerts, memory = pg.step_changes(memory, [_reading(v)] if v else [],
                                         start + i * every, day, settings)
        sent.append([(a["was"], a["verdict"]) for a in alerts])
    return sent, memory


def _flat(sent):
    return [x for check in sent for x in check]


def test_first_sight_is_the_baseline_and_sends_nothing_unless_at_risk():
    sent, mem = _run(["Behind"] * 5)
    assert _flat(sent) == []
    assert mem[_TRADE["key"]]["verdict"] == "Behind"


def test_a_trade_first_seen_at_risk_is_pushed_once_it_has_held():
    """2026-11-30: it was taken as the baseline, so nothing was ever said."""
    sent, mem = _run(["At risk"] * 5)
    assert sent == [[], [], [(None, "At risk")], [], []]          # 60 s at the third check
    assert mem[_TRADE["key"]]["verdict"] == "At risk"
    assert _flat(_run(["At risk"] * 5, memory=mem, day="2026-12-02")[0]) == []
    # One that recovers first has only its baseline; a list without it is quiet.
    sent, mem = _run(["At risk", "Behind", "Behind", "Behind"])
    assert _flat(sent) == [] and mem[_TRADE["key"]]["verdict"] == "Behind"
    quiet = {**_SETTINGS, "notify_verdicts": ["Behind"]}
    assert _flat(_run(["At risk"] * 5, settings=quiet)[0]) == []
    title, _lines = pg.change_message({**_reading("At risk"), "was": None})
    assert title == "SPY Put Credit Spread: At risk (when first seen)"


def test_a_change_is_pushed_once_after_it_has_held():
    sent, mem = _run(["On track", "Behind", "Behind", "Behind", "Behind"])
    assert sent == [[], [], [], [("On track", "Behind")], []]     # 60 s at the fourth check
    assert mem[_TRADE["key"]]["sent"] == {"Behind": _DAY}


def test_a_change_that_does_not_hold_is_not_pushed():
    sent, mem = _run(["On track", "Behind", "On track", "Behind", "On track"])
    assert _flat(sent) == [] and mem[_TRADE["key"]]["verdict"] == "On track"


def test_a_verdict_not_asked_for_is_confirmed_silently():
    # On track is not in the list; the later move names it as where it came from.
    sent, _ = _run(["Behind"] + ["On track"] * 3 + ["Near target"] * 3)
    assert _flat(sent) == [("On track", "Near target")]


def test_flapping_across_a_line_sends_each_verdict_once_a_session():
    path = ["On track"] + (["Behind"] * 3 + ["Little change"] * 3) * 3
    sent, mem = _run(path)
    assert _flat(sent) == [("On track", "Behind")]
    again, _ = _run(["Little change"] + ["Behind"] * 3, memory=mem, day="2026-12-02")
    assert _flat(again) == [("Little change", "Behind")]          # a new session may


def test_no_price_changes_nothing_and_resets_the_hold():
    sent, mem = _run(["On track", "Behind", "Behind", "No price", "Behind", "Behind"])
    assert _flat(sent) == [] and mem[_TRADE["key"]]["verdict"] == "On track"
    sent, _ = _run(["On track", "Behind", "Behind", "No price", "Behind", "Behind", "Behind"])
    assert _flat(sent) == [("On track", "Behind")]


def test_the_hold_and_the_list_are_read_from_the_settings():
    now = {**_SETTINGS, "notify_hold_sec": 0, "notify_verdicts": ["Past its stop"]}
    sent, _ = _run(["On track", "Behind", "Past its stop"], settings=now)
    assert sent == [[], [], [("Behind", "Past its stop")]]


def test_a_trade_missing_from_a_check_keeps_its_memory_and_step_copies():
    _sent, mem = _run(["On track", "Behind", "Behind", "Behind"])
    before = {k: dict(v) for k, v in mem.items()}
    _alerts, kept = pg.step_changes(mem, [], 5000.0, _DAY, _SETTINGS)
    assert kept[_TRADE["key"]]["sent"] == {"Behind": _DAY} and mem == before
    _alerts, gone = pg.step_changes(mem, [], 5000.0, "2026-12-09", _SETTINGS)
    assert gone == {}


def test_the_notice_names_the_trade_and_both_verdicts():
    title, lines = pg.change_message({**_reading("At risk"), "was": "Behind"})
    assert title == "SPY Put Credit Spread: At risk (was Behind)"
    assert lines[0] == "Trading: SPY 2026-12-18 600.00/595.00 Put Credit Spread, 2 contracts"
    assert lines[1] == "the sentence for At risk" and "nothing was sent to Schwab" in lines[2]


def test_the_push_goes_to_its_own_category(monkeypatch):
    from shared.notify import channels
    calls = []
    monkeypatch.setattr(channels, "send_telegram",
                        lambda tok, chat, text: calls.append(("telegram", chat)))
    monkeypatch.setattr(channels, "send_discord",
                        lambda hook, embed: calls.append(("discord", hook)))
    cfg = {"enabled": True, "telegram": {"bot_token": "t", "chat_id": 1},
           "routes": {"portfolio_progress": {"discord": "https://progress",
                                             "telegram_chat_id": 9},
                      "portfolio_stop": {"discord": "https://stops"}}}
    alert = {**_reading("At risk"), "was": "Behind"}
    assert pg.send_change(alert, config=cfg) == ["telegram", "discord"]
    assert calls == [("telegram", 9), ("discord", "https://progress")]
    assert pg.send_change(alert, config={"enabled": False}) == []


# ── the cycle ────────────────────────────────────────────────────────────────

def _leg(strike, qty, avg, mark):
    return {"symbol": f"SPY   261218P{int(strike * 1000):08d}", "underlying": "SPY",
            "asset_type": "OPTION", "quantity": qty, "avg_price": avg,
            "market_value": qty * mark * 100}


def _state(cost, label="Trading", proxy_up=True):
    """A 600/595 put credit spread opened for 1.00, now ``cost`` to buy back."""
    state = PortfolioState()
    state.raw_model = {"holdings": [], "sectors": [], "accounts": [
        {"label": label, "positions": [_leg(600, -2, 2.50, cost + 1.0),
                                       _leg(595, 2, 1.50, 1.0)]}]}
    state.proxy_up = proxy_up
    return state


class _NoStops:
    known = True
    sold = False

    def ended(self, trade):
        return self.sold

    def stops_known(self, trade, settings):
        return self.known

    def stop_of(self, trade, settings):
        return None


@pytest.fixture
def config(monkeypatch):
    live = {**_SETTINGS, "notify_hold_sec": 0}
    monkeypatch.setattr(portfolio_config, "progress", lambda: live)
    monkeypatch.setattr(portfolio_config, "stop_alerts",
                        lambda: {"skip": ["IRA"], "stop": "fixed", "fallback": "none"})
    monkeypatch.setattr(pg.tos_order_config, "settings", lambda: _TOS)
    return live


def _notifier(tmp_path):
    sent = []
    return pg.Notifier(path=tmp_path / "progress_alerts.json", sender=sent.append,
                       monitor=_NoStops()), sent


def test_cycle_pushes_a_change_once_and_remembers_across_a_restart(tmp_path, config):
    note, sent = _notifier(tmp_path)
    assert note.cycle(_state(0.80), _OPEN) == []                   # baseline: On track
    (alert,) = note.cycle(_state(1.60), _OPEN + dt.timedelta(seconds=5))
    assert (alert["was"], alert["verdict"]) == ("On track", "At risk")
    assert "60% of the way to the stop" in alert["detail"]
    assert note.cycle(_state(1.60), _OPEN + dt.timedelta(seconds=10)) == []
    fresh, sent2 = _notifier(tmp_path)                             # a restart
    assert fresh.cycle(_state(1.60), _OPEN + dt.timedelta(seconds=15)) == []
    assert fresh.cycle(_state(1.20), _OPEN + dt.timedelta(seconds=20))[0]["verdict"] == "Behind"
    assert fresh.cycle(_state(1.60), _OPEN + dt.timedelta(seconds=25)) == []   # At risk: sent today
    assert len(sent) == 1 and len(sent2) == 1


def test_cycle_does_nothing_off_session_switched_off_or_in_a_skipped_account(
        tmp_path, config):
    note, sent = _notifier(tmp_path)
    note.cycle(_state(0.80), _OPEN)
    moved = _state(1.60)
    assert note.cycle(moved, _CLOSED) == []
    assert note.cycle(_state(1.60, proxy_up=False), _OPEN) == []
    config["notify"] = False
    assert note.cycle(moved, _OPEN) == []
    config["notify"] = True
    config["enabled"] = False
    assert note.cycle(moved, _OPEN) == []
    config["enabled"] = True
    ira, ira_sent = _notifier(tmp_path / "ira")
    ira.cycle(_state(0.80, label="Roth IRA"), _OPEN)
    assert ira.cycle(_state(1.60, label="Roth IRA"), _OPEN) == [] and ira_sent == []
    assert len(note.cycle(moved, _OPEN)) == 1                      # the partner: it does fire


def test_a_trade_whose_orders_are_unread_changes_nothing(tmp_path, config):
    note, sent = _notifier(tmp_path)
    note.cycle(_state(0.80), _OPEN)
    note._monitor.known = False
    assert note.cycle(_state(1.60), _OPEN) == []
    note._monitor.known = True
    assert len(note.cycle(_state(1.60), _OPEN)) == 1              # the partner


def test_a_trade_that_was_sold_is_not_read(tmp_path, config):
    note, sent = _notifier(tmp_path)
    note.cycle(_state(0.80), _OPEN)
    note._monitor.sold = True
    assert note.cycle(_state(1.60), _OPEN) == []
    note._monitor.sold = False
    assert len(note.cycle(_state(1.60), _OPEN)) == 1              # the partner


def test_stops_known_is_about_the_read_not_about_having_a_stop(tmp_path):
    from services.portfolio_svc import stop_alerts as sa

    class _Book:
        def __init__(self, answer):
            self.answer = answer

        def stops(self, label, settings):
            return self.answer

    trade = {"account": "Trading"}
    unread, none_found = (sa.Monitor(path=tmp_path / "m.json", orders=_Book(a))
                          for a in (None, []))
    assert unread.stops_known(trade, {"stop": "schwab"}) is False
    assert none_found.stops_known(trade, {"stop": "schwab"}) is True
    assert unread.stops_known(trade, {"stop": "fixed"}) is True


def test_cycle_never_raises(tmp_path, config):
    note, _sent = _notifier(tmp_path)
    state = PortfolioState()
    state.proxy_up = True
    state.raw_model = {"accounts": "not a list"}
    assert note.cycle(state, _OPEN) == []
