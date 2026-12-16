"""What is coming up for an open option trade: earnings, ex-dividend, assignment,
pin. Unknown is said, never read as clear; a warning is pushed once."""
import datetime as dt

import pytest

from services.portfolio_svc import events as ev
from services.portfolio_svc import progress, scheduler, stop_alerts
from services.portfolio_svc.state import PortfolioState
from shared import dividends as divs
from shared import earnings as earn
from shared import market_calendar as mc
from shared import portfolio_config

_S = dict(portfolio_config.DEFAULTS["events"])
_TODAY = "2026-12-01"
_OPEN = dt.datetime(2026, 12, 1, 10, 0, tzinfo=mc.CT)
_NONE = ("unknown", None)
_CLEAR = ("upcoming", "2027-02-01")


def _leg(strike, right="P", short=True, mark=1.0):
    return {"short": short, "right": right, "strike": strike, "mark": mark}


def _trade(*legs, underlying="XYZ", expiry="2026-12-18"):
    return {"key": f"Trading|{underlying}", "account": "Trading", "underlying": underlying,
            "expiry": expiry, "label": "Put Credit Spread", "strikes": "100.00/95.00",
            "legs": list(legs) or [_leg(100.0), _leg(95.0, short=False)]}


def _find(trade=None, price=110.0, earnings=_CLEAR, dividends=("none", []), today=_TODAY, **s):
    return ev.find(trade or _trade(), price, earnings, dividends, today, {**_S, **s})


def _kinds(lines):
    return [(x["kind"], x["warn"]) for x in lines]


# ── earnings ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("report, want", [
    ("2026-12-01", [("earnings", True)]),        # today
    ("2026-12-04", [("earnings", True)]),
    ("2026-12-05", [("earnings", False)]),
    ("2026-12-18", [("earnings", False)]),       # expiration day
    ("2026-12-19", []),
    ("2026-11-30", []),                          # past
])
def test_earnings_inside_the_trades_life(report, want):
    assert _kinds(_find(earnings=("upcoming", report))) == want


def test_an_earnings_date_not_known_is_said_but_not_for_a_fund_or_an_index():
    assert _find(earnings=_NONE)[0]["text"] == "Earnings date not known."
    assert _find(_trade(underlying="SPY"), earnings=_NONE) == []
    for index in ("$SPX", "SPXW", "$NDX"):
        assert _find(_trade(_leg(100.0), underlying=index, expiry=_TODAY), price=90.0,
                     earnings=("upcoming", _TODAY), dividends=("unknown", [])) == []


def test_the_text_says_the_date_and_how_far_away_it_is():
    assert _find(earnings=("upcoming", "2026-12-02"))[0]["text"] == (
        "Earnings 2026-12-02 (tomorrow), before it expires.")


# ── ex-dividend ──────────────────────────────────────────────────────────────

_DIV = ("ok", [{"ex_date": "2026-12-03", "amount": 0.50}])


def _call(price_mark, strike=100.0):
    return _trade(_leg(strike, "C", mark=price_mark), _leg(105.0, "C", short=False))


def test_a_short_call_in_the_money_with_less_time_value_than_the_dividend_is_a_warning():
    (line, *_rest) = _find(_call(10.3), price=110.0, dividends=_DIV)
    assert (line["kind"], line["warn"]) == ("dividend", True)
    assert "0.50 dividend" in line["text"] and "assigned before it" in line["text"]
    lines = _find(_call(10.6), price=110.0, dividends=_DIV)      # 0.60 of time value
    assert ("dividend", False) in _kinds(lines)
    assert ("dividend", False) in _kinds(_find(_call(1.0), price=99.0, dividends=_DIV))


def test_an_unknown_amount_or_mark_is_not_read_as_safe_and_no_price_is_no_claim():
    unknown = ("ok", [{"ex_date": "2026-12-03", "amount": None}])
    assert ("dividend", True) in _kinds(_find(_call(15.0), price=110.0, dividends=unknown))
    assert ("dividend", True) in _kinds(_find(_call(None), price=110.0, dividends=_DIV))
    assert _kinds(_find(_call(10.3), price=None, dividends=_DIV)) == [("dividend", False)]


@pytest.mark.parametrize("ex, want", [
    ("2026-12-01", []),                          # already ex: the holder exercised yesterday
    ("2026-12-04", [("dividend", True)]),
    ("2026-12-05", [("dividend", False)]),
    ("2026-12-19", []),
])
def test_ex_dividend_window(ex, want):
    lines = _find(_call(10.3), price=110.0, assign_time_value=0.0,
                  dividends=("ok", [{"ex_date": ex, "amount": 0.5}]))
    assert [k for k in _kinds(lines) if k[0] == "dividend"] == want


def test_a_dividend_is_nothing_to_a_trade_short_no_call():
    assert _find(dividends=_DIV) == []
    assert _find(_trade(_leg(100.0, "C", short=False)), dividends=("unknown", [])) == []
    assert _kinds(_find(_call(1.0), price=99.0, dividends=("unknown", []))) == [
        ("dividend_unknown", False)]


# ── assignment and pin ───────────────────────────────────────────────────────

def test_a_short_leg_in_the_money_warns_on_little_time_or_little_time_value():
    put = _trade(_leg(100.0, "P", mark=4.0))
    assert _kinds(_find(put, price=97.0)) == [("assignment", False)]      # 1.00 of time value
    assert _kinds(_find(put, price=96.05)) == [("assignment", True)]      # 0.05 left
    late = _trade(_leg(100.0, "P", mark=4.0), expiry="2026-12-04")
    (line,) = _find(late, price=97.0)
    assert line["warn"] and line["text"] == (
        "The short 100.00 put is 3.00 in the money with 1.00 of time value left: "
        "it could be assigned.")
    assert _find(put, price=100.0) == [] and _find(put, price=None) == []


def test_a_long_leg_is_never_assigned():
    assert _find(_trade(_leg(100.0, "P", short=False)), price=50.0) == []


def test_pin_only_on_expiration_day_next_to_the_strike_and_out_of_the_money():
    today = _trade(_leg(100.0, "P"), expiry=_TODAY)
    assert _kinds(_find(today, price=100.4)) == [("pin", True)]
    assert _find(today, price=100.6) == []
    assert _find(_trade(_leg(100.0, "P")), price=100.4) == []
    assert _kinds(_find(today, price=99.9)) == [("assignment", True)]


def test_warnings_come_first():
    lines = _find(_trade(_leg(100.0, "P", mark=4.0), expiry="2026-12-04"), price=97.0,
                  earnings=_NONE)
    assert [x["warn"] for x in lines] == [True, False]


# ── the calendars ────────────────────────────────────────────────────────────

def _stores(tmp_path, recorded="2026-11-30T12:00:00+00:00", ran="2026-11-30"):
    e, d = tmp_path / "e.db", tmp_path / "d.db"
    conn = earn.init_db(e)
    conn.executemany("INSERT INTO earnings VALUES (?,?,NULL,NULL,?)", [
        ("XYZ", "2026-12-10", recorded),
        ("OLD", "2026-12-05", "2026-10-30T12:00:00+00:00"), ("OLD", "2026-12-15", recorded)])
    conn.commit(), conn.close()
    conn = divs.init_db(d)
    divs.upsert(conn, [{"symbol": "XYZ", "ex_date": "2026-12-03", "amount": 0.5}])
    divs.set_coverage(conn, {"XYZ": "ok", "NON": "none", "ERR": "error"}, ran)
    divs.set_last_run_day(conn, ran)
    conn.close()
    return e, d


def _read(tmp_path, symbols=("XYZ", "NON", "ERR", "OLD"), **kw):
    e, d = _stores(tmp_path, **kw)
    return ev.read_calendars(symbols, _TODAY, "2026-12-18", _S, earnings_db=e, dividends_db=d)


def test_the_calendars_answer_and_what_they_do_not_know_is_unknown(tmp_path):
    got = _read(tmp_path)
    assert got["XYZ"]["earnings"] == ("upcoming", "2026-12-10")
    assert got["XYZ"]["dividends"][0] == "ok"
    assert got["XYZ"]["dividends"][1][0]["ex_date"] == "2026-12-03"
    assert got["NON"] == {"earnings": ("unknown", None), "dividends": ("none", [])}
    assert got["ERR"]["dividends"][0] == "unknown"
    # A date the last pulls no longer list is not the date.
    assert got["OLD"]["earnings"] == ("upcoming", "2026-12-15")


def test_a_calendar_that_stopped_being_refreshed_knows_nothing(tmp_path):
    got = _read(tmp_path, recorded="2026-11-20T12:00:00+00:00", ran="2026-11-20")
    assert all(a == {"earnings": ("unknown", None), "dividends": ("unknown", [])}
               for a in got.values())
    missing = ev.read_calendars(("XYZ",), _TODAY, "2026-12-18", _S,
                                earnings_db=tmp_path / "no.db", dividends_db=tmp_path / "no2.db")
    assert missing["XYZ"]["earnings"][0] == "unknown"


def test_the_calendars_are_read_again_on_their_interval_or_a_new_symbol():
    reads, clock = [], [0.0]
    cal = ev.Calendars(read=lambda *a: reads.append(a) or {}, clock=lambda: clock[0])
    cal.get([_trade()], _TODAY, _S)
    clock[0] = 599.0
    cal.get([_trade()], _TODAY, _S)
    assert len(reads) == 1
    clock[0] = 600.0
    cal.get([_trade()], _TODAY, _S)
    cal.get([_trade(), _trade(underlying="ABC")], _TODAY, _S)
    assert len(reads) == 3 and reads[2][0] == ("ABC", "XYZ")
    assert cal.get([_trade(underlying="$SPX")], _TODAY, _S) == {} and len(reads) == 3


# ── prices ───────────────────────────────────────────────────────────────────

def test_an_old_price_is_no_price_in_the_session_only():
    prices = {"XYZ": (101.0, 0.0)}
    closed = _OPEN.replace(hour=18)
    assert ev.price_of(prices, "XYZ", _OPEN, _S, clock=lambda: 900.0) == 101.0
    assert ev.price_of(prices, "XYZ", _OPEN, _S, clock=lambda: 901.0) is None
    assert ev.price_of(prices, "XYZ", closed, _S, clock=lambda: 9e9) == 101.0
    assert ev.price_of(prices, "ABC", _OPEN, _S) is None


def test_a_stock_tick_is_kept_held_or_not_and_an_option_tick_is_not():
    from src.live import apply_option_tick
    state = PortfolioState()
    scheduler.apply_tick_to_state(state, {"symbol": "XYZ", "last": 101.5, "net_change": 1})
    assert state.prices["XYZ"][0] == 101.5
    scheduler.apply_tick_to_state(state, {"symbol": "XYZ", "last": 0, "net_change": 0})
    assert state.prices["XYZ"][0] == 101.5
    scheduler.apply_tick_to_state(state, {"symbol": "OPT", "mark": 2.0, "last": 2.0},
                                  apply_option_tick)
    assert "OPT" not in state.prices


def test_the_stocks_under_the_option_legs_are_streamed_but_no_index():
    from src.live import stream_symbols
    model = {"holdings": [
        {"symbol": "XYZ   261218P00100000", "asset_type": "OPTION", "underlying": "XYZ"},
        {"symbol": "SPXW  261218P06000000", "asset_type": "OPTION", "underlying": "$SPX"}]}
    assert stream_symbols(model) == ["XYZ", "SPY"]


# ── the trade, the table, the push ───────────────────────────────────────────

def _pos(strike, qty, mark, right="P", expiry="261204"):
    return {"symbol": f"XYZ   {expiry}{right}{int(strike * 1000):08d}", "underlying": "XYZ",
            "asset_type": "OPTION", "quantity": qty, "avg_price": 2.5 if qty < 0 else 1.5,
            "market_value": qty * mark * 100}


def _state(price=97.0):
    state = PortfolioState()
    state.raw_model = {"holdings": [], "sectors": [], "accounts": [
        {"label": "Trading", "positions": [_pos(100, -2, 4.0), _pos(95, 2, 1.0)]}]}
    state.proxy_up = True
    if price is not None:
        state.prices = {"XYZ": (price, ev.time.monotonic())}
    return state


class _Cal:
    def get(self, trades, today, settings):
        return {"XYZ": {"earnings": _CLEAR, "dividends": ("none", [])}}


def test_a_trade_carries_its_legs_short_first():
    (trade,) = stop_alerts.watched_trades(_state().raw_model["accounts"], [], _TODAY)
    assert trade["legs"] == [
        {"short": True, "right": "P", "strike": 100.0, "mark": 4.0},
        {"short": False, "right": "P", "strike": 95.0, "mark": 1.0}]


def test_the_progress_row_says_what_is_coming_up(monkeypatch):
    monkeypatch.setattr(ev, "CALENDARS", _Cal())
    state = _state()
    payload = {"account_groups": [{}]}
    progress.attach(payload, state.raw_model, prices=state.prices, now=_OPEN)
    (row,) = payload["account_groups"][0]["progress_rows"]
    assert row["underlying"] == "XYZ" and row["coming_tone"] == "warn"
    assert "could be assigned" in row["coming"]
    assert "could be assigned" in row["coming_warn"]
    payload = {"account_groups": [{}]}
    progress.attach(payload, state.raw_model, prices={}, now=_OPEN)
    (row,) = payload["account_groups"][0]["progress_rows"]
    assert (row["coming"], row["coming_tone"], row["coming_warn"]) == ("–", "flat", "")


@pytest.fixture
def config(monkeypatch):
    live = {**_S, "notify_hold_sec": 0}
    monkeypatch.setattr(portfolio_config, "events", lambda: live)
    monkeypatch.setattr(portfolio_config, "stop_alerts", lambda: {"skip": ["IRA"]})
    return live


def _notifier(tmp_path):
    sent = []
    return ev.Notifier(path=tmp_path / "e.json", sender=sent.append, calendars=_Cal()), sent


def test_a_warning_is_pushed_once_a_session_and_not_again_after_a_restart(tmp_path, config):
    n, sent = _notifier(tmp_path)
    ((trade, line),) = n.cycle(_state(), _OPEN)
    assert line["kind"] == "assignment"
    assert n.cycle(_state(), _OPEN + dt.timedelta(seconds=5)) == []
    fresh, _ = _notifier(tmp_path)
    assert fresh.cycle(_state(), _OPEN + dt.timedelta(seconds=10)) == []
    assert len(fresh.cycle(_state(), _OPEN + dt.timedelta(days=1))) == 1
    assert len(sent) == 1


def test_nothing_is_pushed_without_a_price_off_session_or_switched_off(tmp_path, config):
    n, sent = _notifier(tmp_path)
    assert n.cycle(_state(price=None), _OPEN) == []
    assert n.cycle(_state(price=110.0), _OPEN) == []
    assert n.cycle(_state(), _OPEN.replace(hour=18)) == []
    config["notify"] = False
    assert n.cycle(_state(), _OPEN) == []
    config["notify"] = True
    assert len(n.cycle(_state(), _OPEN)) == 1 and len(sent) == 1      # the partner


def test_the_hold_and_the_once_only_rule():
    t = _trade()
    line = {"kind": "earnings", "warn": True, "id": "earnings:2026-12-03", "text": "x"}
    s = {**_S, "notify_hold_sec": 60}
    alerts, mem = ev.step({}, [(t, line)], 0.0, _TODAY, s)
    assert alerts == []
    alerts, mem = ev.step(mem, [(t, line)], 60.0, _TODAY, s)
    assert alerts == [(t, line)]
    for day in (_TODAY, "2026-12-02"):                # a dated line is told once, ever
        alerts, mem = ev.step(mem, [(t, line)], 9e6, day, s)
        assert alerts == []
    moved = {**line, "id": "earnings:2026-12-09"}
    alerts, mem = ev.step(mem, [(t, moved)], 9e6, "2026-12-02", {**s, "notify_hold_sec": 0})
    assert alerts == [(t, moved)]
    _alerts, gone = ev.step(mem, [], 9e6, "2026-12-31", s)
    assert gone == {}


def test_a_blip_resets_the_hold():
    t, line = _trade(), {"kind": "assignment", "warn": True, "id": "a", "text": "x"}
    _a, mem = ev.step({}, [(t, line)], 0.0, _TODAY, _S)
    _a, mem = ev.step(mem, [], 30.0, _TODAY, _S)
    alerts, mem = ev.step(mem, [(t, line)], 70.0, _TODAY, _S)
    assert alerts == []


def test_one_push_for_everything_due_and_it_goes_to_its_own_category(monkeypatch):
    from shared.notify import channels
    calls = []
    monkeypatch.setattr(channels, "send_telegram",
                        lambda tok, chat, text: calls.append((chat, text)))
    monkeypatch.setattr(channels, "send_discord", lambda hook, embed: calls.append(hook))
    cfg = {"enabled": True, "telegram": {"bot_token": "t", "chat_id": 1},
           "routes": {"portfolio_event": {"discord": "https://event", "telegram_chat_id": 9}}}
    line = {"kind": "earnings", "warn": True, "id": "e", "text": "Earnings soon."}
    alerts = [(_trade(), line), (_trade(underlying="ABC"), line)]
    assert ev.send(alerts, config=cfg) == [["telegram", "discord"]]
    (chat, text), hook = calls
    assert chat == 9 and hook == "https://event"
    assert "2 option trades" in text and "ABC" in text and "nothing was sent to Schwab" in text


def test_cycle_never_raises(tmp_path, config):
    n, _sent = _notifier(tmp_path)
    state = _state()
    state.raw_model = {"accounts": "not a list"}
    assert n.cycle(state, _OPEN) == []


def test_a_trade_that_was_sold_gets_no_warning(tmp_path, config, monkeypatch):
    n, sent = _notifier(tmp_path)
    monkeypatch.setattr(stop_alerts.MONITOR, "ended", lambda trade: True)
    assert n.cycle(_state(), _OPEN) == [] and sent == []
