"""The scheduled summary of the open option trades: when it is due, what it
says, and that each slot is sent once."""
import datetime as dt

import pytest

from services.portfolio_svc import digest as dg
from services.portfolio_svc import progress as pg
from services.portfolio_svc.state import PortfolioState
from shared import market_calendar as mc
from shared import portfolio_config

_SETTINGS = {"enabled": True, "after_open_min": [30], "before_close_min": [30],
             "grace_min": 20}
_DAY = dt.date(2026, 12, 1)
_HALF_DAY = dt.date(2026, 11, 27)
_TOS = {"stop_type": "fixed",
        "credit": {"stop_pct": 100.0, "trail_pct": 100.0, "target_pct": 50.0},
        "debit": {"stop_pct": 50.0, "trail_pct": 50.0, "target_pct": 70.0}}


def _at(hour, minute, day=_DAY):
    return dt.datetime(day.year, day.month, day.day, hour, minute, tzinfo=mc.CT)


def _hm(day, settings=_SETTINGS):
    return [(name, when.astimezone(mc.CT).strftime("%H:%M"))
            for name, when in dg.slots(day, settings)]


# ── when ─────────────────────────────────────────────────────────────────────

def test_slots_are_measured_from_the_days_own_open_and_close():
    assert _hm(_DAY) == [("open+30", "09:00"), ("close-30", "14:30")]
    assert _hm(_HALF_DAY) == [("open+30", "09:00"), ("close-30", "11:30")]
    assert _hm(dt.date(2026, 11, 26)) == [] and _hm(dt.date(2026, 11, 28)) == []


def test_slots_outside_the_session_or_at_one_instant_are_one_or_none():
    s = {**_SETTINGS, "after_open_min": [30, 360], "before_close_min": [30, 600]}
    assert _hm(_DAY, s) == [("open+30", "09:00"), ("open+360", "14:30")]
    assert _hm(_DAY, {**_SETTINGS, "after_open_min": [], "before_close_min": []}) == []


def test_due_inside_the_grace_once_and_not_before_or_after():
    assert dg.due(_at(8, 59), set(), _SETTINGS) == []
    assert dg.due(_at(9, 0), set(), _SETTINGS) == ["open+30"]
    assert dg.due(_at(9, 19), set(), _SETTINGS) == ["open+30"]
    assert dg.due(_at(9, 20), set(), _SETTINGS) == []
    assert dg.due(_at(9, 5), {"open+30"}, _SETTINGS) == []
    assert dg.due(_at(14, 30), {"open+30"}, _SETTINGS) == ["close-30"]


def test_due_never_after_the_days_close():
    s = {**_SETTINGS, "before_close_min": [0], "after_open_min": []}
    assert dg.due(_at(15, 0), set(), s) == ["close-0"]
    assert dg.due(_at(15, 1), set(), s) == []
    assert dg.due(_at(12, 1, _HALF_DAY), set(), s) == []


# ── what ─────────────────────────────────────────────────────────────────────

def _trade(account="Trading", underlying="SPY", side="credit", entry=1.0, mark=0.75,
           contracts=2.0, expiry="2026-12-18"):
    return {"key": f"{account}|{underlying}", "account": account, "underlying": underlying,
            "expiry": expiry, "label": "Put Credit Spread", "strikes": "600.00/595.00",
            "contracts": contracts, "side": side, "entry": entry, "mark": mark}


def _reading(verdict, **kw):
    return {"trade": _trade(**kw), "verdict": verdict, "tone": pg.VERDICTS[verdict],
            "detail": f"the {verdict} sentence."}


def test_open_result_is_signed_by_the_side():
    assert dg.open_result(_trade()) == pytest.approx(50.0)
    assert dg.open_result(_trade(mark=1.6)) == pytest.approx(-120.0)
    assert dg.open_result(_trade(side="debit", entry=2.0, mark=1.5)) == pytest.approx(-100.0)
    assert dg.open_result(_trade(mark=None)) is None


def test_the_summary_is_worst_first_within_each_account():
    ((title, lines),) = dg.build([
        _reading("On track", underlying="AAA"), _reading("At risk", underlying="BBB", mark=1.6),
        _reading("Target reached", underlying="CCC", mark=0.4),
        _reading("Behind", account="Second", underlying="DDD", mark=1.2)])
    assert title == "4 open option trades, 2 to look at"
    assert lines[0] == "Open profit and loss $+10.00 before commissions.".replace("$+", "+$")
    assert lines[1] == "Trading:" and lines[5] == "Second:"
    assert [line.split()[1:3] for line in lines[2:5]] == [
        ["At", "risk,"], ["Target", "reached,"], ["On", "track,"]]
    assert lines[2] == ("• At risk, -$120.00: BBB 2026-12-18 600.00/595.00 "
                        "Put Credit Spread ×2. the At risk sentence.")
    assert "nothing was sent to Schwab" in lines[-1]


def test_a_trade_without_a_price_is_listed_and_left_out_of_the_total():
    ((title, lines),) = dg.build([_reading("On track"), _reading("No price", mark=None)])
    assert title == "2 open option trades"
    assert lines[0].startswith("Open profit and loss +$50.00")
    assert "1 without a price left out" in lines[0]
    assert any(line.startswith("• No price: ") for line in lines)
    ((title, lines),) = dg.build([_reading("No price", mark=None)])
    assert title == "1 open option trade" and lines[0] == "Trading:"


def test_what_is_coming_up_is_on_the_trades_line_and_a_warning_counts():
    unknown = {"kind": "earnings_unknown", "warn": False, "id": "", "text": "Earnings date not known."}
    soon = {"kind": "earnings", "warn": True, "id": "x", "text": "Earnings 2026-12-03."}
    ((title, lines),) = dg.build([{**_reading("On track"), "events": [soon, unknown]},
                                  {**_reading("On track", underlying="QQQ"),
                                   "events": [{**soon, "warn": False}]}])
    assert title == "2 open option trades, 1 to look at"
    assert "the On track sentence. Earnings 2026-12-03." in lines[2]
    assert not any("not known" in line for line in lines)


def test_no_trades_is_no_message_and_every_verdict_has_a_place():
    assert dg.build([]) == []
    assert set(dg.ORDER) == set(pg.VERDICTS) and set(dg.LOOK) <= set(dg.ORDER)


def test_a_long_summary_is_split_without_losing_a_trade():
    many = [_reading("On track", underlying=f"T{i:03d}") for i in range(80)]
    parts = dg.build(many)
    assert len(parts) > 1
    assert parts[0][0] == f"80 open option trades (1 of {len(parts)})"
    assert all(len("\n".join(lines)) <= dg.stop_alerts.MAX_CHARS for _t, lines in parts)
    text = "\n".join(line for _t, lines in parts for line in lines)
    assert all(f"T{i:03d}" in text for i in range(80))


def test_the_push_goes_to_its_own_category(monkeypatch):
    from shared.notify import channels
    calls = []
    monkeypatch.setattr(channels, "send_telegram",
                        lambda tok, chat, text: calls.append(("telegram", chat)))
    monkeypatch.setattr(channels, "send_discord",
                        lambda hook, embed: calls.append(("discord", hook, embed["color"])))
    cfg = {"enabled": True, "telegram": {"bot_token": "t", "chat_id": 1},
           "routes": {"portfolio_digest": {"discord": "https://digest",
                                           "telegram_chat_id": 9}}}
    readings = [_reading("On track"), _reading("At risk")]
    assert dg.send(dg.build(readings), readings, config=cfg) == [["telegram", "discord"]]
    assert calls == [("telegram", 9), ("discord", "https://digest", pg._COLOR["neg"])]


# ── the cycle ────────────────────────────────────────────────────────────────

def _leg(strike, qty, avg, mark):
    return {"symbol": f"SPY   261218P{int(strike * 1000):08d}", "underlying": "SPY",
            "asset_type": "OPTION", "quantity": qty, "avg_price": avg,
            "market_value": qty * mark * 100}


def _state(label="Trading", proxy_up=True, positions=None):
    state = PortfolioState()
    if positions is None:
        positions = [_leg(600, -2, 2.50, 1.80), _leg(595, 2, 1.50, 1.0)]
    state.raw_model = {"holdings": [], "sectors": [],
                       "accounts": [{"label": label, "positions": positions}]}
    state.proxy_up = proxy_up
    return state


class _NoStops:
    sold = False

    def ended(self, trade):
        return self.sold

    def stop_of(self, trade, settings):
        return None


@pytest.fixture
def config(monkeypatch):
    live = dict(_SETTINGS)
    monkeypatch.setattr(portfolio_config, "digest", lambda: live)
    monkeypatch.setattr(portfolio_config, "stop_alerts", lambda: {"skip": ["IRA"]})
    monkeypatch.setattr(dg.tos_order_config, "settings", lambda: _TOS)
    return live


def _digest(tmp_path):
    sent = []
    return dg.Digest(path=tmp_path / "d.json", sender=lambda m, r: sent.append(m),
                     monitor=_NoStops()), sent


def test_cycle_sends_each_slot_once_and_remembers_across_a_restart(tmp_path, config):
    d, sent = _digest(tmp_path)
    assert d.cycle(_state(), _at(8, 45)) == []
    ((title, lines),) = d.cycle(_state(), _at(9, 0))
    assert title == "1 open option trade" and "+$40.00" in lines[2]
    assert d.cycle(_state(), _at(9, 1)) == []
    fresh, sent2 = _digest(tmp_path)
    assert fresh.cycle(_state(), _at(9, 2)) == []
    assert len(fresh.cycle(_state(), _at(14, 30))) == 1
    assert len(fresh.cycle(_state(), _at(9, 0, dt.date(2026, 12, 2)))) == 1
    assert len(sent) == 1 and len(sent2) == 2


def test_a_slot_waits_for_the_proxy_within_its_grace(tmp_path, config):
    d, sent = _digest(tmp_path)
    assert d.cycle(_state(proxy_up=False), _at(9, 0)) == []
    not_loaded = PortfolioState()
    not_loaded.proxy_up, not_loaded.raw_model = True, {"holdings": []}
    assert d.cycle(not_loaded, _at(9, 5)) == []
    assert len(d.cycle(_state(), _at(9, 10))) == 1 and len(sent) == 1


def test_off_a_skipped_account_and_no_trades_send_nothing(tmp_path, config):
    config["enabled"] = False
    d, sent = _digest(tmp_path)
    assert d.cycle(_state(), _at(9, 0)) == []
    config["enabled"] = True
    assert d.cycle(_state(label="Roth IRA"), _at(9, 0)) == []
    d2, sent2 = _digest(tmp_path / "empty")
    assert d2.cycle(_state(positions=[]), _at(9, 0)) == []
    assert sent == [] and sent2 == []


def test_cycle_never_raises(tmp_path, config):
    d, _sent = _digest(tmp_path)
    state = PortfolioState()
    state.proxy_up, state.raw_model = True, {"accounts": "not a list"}
    assert d.cycle(state, _at(9, 0)) == []


def test_a_trade_that_was_sold_is_not_in_the_summary(tmp_path, config):
    d, sent = _digest(tmp_path)
    d._monitor.sold = True
    assert d.cycle(_state(), _at(9, 0)) == [] and sent == []
