"""feeds_runtime: the futures gamma build's final review fixes.

1. Futures take what room is left: the equity ensures run first, so a futures
   band that does not fit is the one refused, and its refusal is logged once.
4. The band's front contract rolls at the option-holding contract's expiry
   (``[futures] band_roll_days``), not the Macro Board's eight-day roll.
6. The 00:00 calendar-day change does not refuse a band that is still served.
7. An instruments answer with no front contract waits out the failure backoff.
"""
import copy
import json
import logging
import sys
from datetime import date, datetime, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import chain_subscriptions as cs  # noqa: E402
import pytest  # noqa: E402
from shared import feeds_config as fc  # noqa: E402
from test_feeds_runtime import nested  # noqa: E402
from test_feeds_runtime_futures import (  # noqa: E402
    CT, FEnv, INSTR, NESTED, PRICE, STREAMER, futures_cfg)

TODAY = date(2026, 12, 18)


def _assigned_env(monkeypatch):
    """A shadow-mode env with XLE assigned to tastytrade and /ES collected."""
    env = FEnv(monkeypatch, assign={"tastytrade": ["XLE"]})
    env.rt.subs._get_nested = (
        lambda name: NESTED if name.startswith("/") else nested(name))
    return env


def _cap(env, cap):
    """Give the fake feed a hard room of ``cap`` items: an over-size subscribe
    accepts what fits (the runtime undoes a partial add) and an unsubscribe
    frees its room."""
    held = set()
    feed = env.feed

    def subscribe(items, reserve=False):
        out = []
        for it in items:
            if len(held) >= cap:
                break
            held.add(it)
            out.append(it)
        return out

    def unsubscribe(items):
        held.difference_update(items)

    feed.subscribe = subscribe
    feed.unsubscribe = unsubscribe
    return held


def _equity_items():
    return len(cs.UNDERLYING_EVENTS) + 4 * len(cs.OPTION_EVENTS)


# -- 1. equity first ---------------------------------------------------------

def test_equity_wins_the_room_and_the_future_is_refused(monkeypatch, caplog):
    env = _assigned_env(monkeypatch)
    # Measure what the /ES band takes on its own first.
    probe = _assigned_env(monkeypatch)
    probe.price()
    probe.rt._tick_futures()
    fut_items = len(probe.rt.subs._get("/ES").items)
    assert fut_items > _equity_items()
    # Room for the future alone, or the equity alone, never both.
    _cap(env, fut_items + 1)
    env.price()                       # a price already held (a restart's book)
    with caplog.at_level(logging.WARNING):
        for _ in range(5):
            env.rt.tick_once()
            env.clock.t += 60.0
    assert "XLE" in env.rt.subs.symbols()
    assert env.rt.subs._get("XLE").day == TODAY
    st = env.rt.subs._get("/ES")
    assert st is None or not st.contracts
    refused = [r for r in caplog.records
               if "/ES" in r.getMessage() and "refused" in r.getMessage()]
    assert len(refused) == 1, [r.getMessage() for r in caplog.records]


def test_a_future_with_no_room_even_for_itself_logs_once(monkeypatch, caplog):
    env = _assigned_env(monkeypatch)
    _cap(env, _equity_items())        # the equity fills the room exactly
    with caplog.at_level(logging.WARNING):
        for _ in range(5):
            env.rt.tick_once()
            env.clock.t += 60.0
    assert env.rt.subs._get("XLE").day == TODAY
    refused = [r for r in caplog.records
               if "/ES" in r.getMessage() and "refused" in r.getMessage()]
    assert len(refused) == 1, [r.getMessage() for r in caplog.records]


# -- 4. the band rolls at the option-holding contract's expiry ---------------

def _band_on(monkeypatch, day, streamer, **futures):
    env = FEnv(monkeypatch, futures={**fc.DEFAULTS["futures"],
                                     "gamma": "collect", **futures})
    env.rt._today = lambda: day
    env.rt._now_ct = lambda: datetime.combine(day, time(10, 0), tzinfo=CT)
    env.rt.tick_once()
    env.feed.book.apply("Trade", {"eventSymbol": streamer, "price": PRICE,
                                  "dayVolume": 10}, env.clock())
    env.rt.tick_once()
    return env.rt.subs._get("/ES")


def test_band_holds_the_expiring_contracts_options_in_roll_week(monkeypatch):
    st = _band_on(monkeypatch, date(2026, 12, 14), "/ESZ26:XCME")
    assert st is not None and st.code == "/ESZ6"
    assert st.contracts and {c.underlying for c in st.contracts} == {"/ESZ6"}


def test_band_moves_to_the_next_contract_after_expiry(monkeypatch):
    st = _band_on(monkeypatch, date(2026, 12, 21), STREAMER)
    assert st is not None and st.code == "/ESH7"
    assert st.contracts and {c.underlying for c in st.contracts} == {"/ESH7"}


def test_front_on_the_saturday_after_expiry_is_the_next_contract(monkeypatch):
    env = FEnv(monkeypatch)
    assert env.rt._front("/ES", date(2026, 12, 19)).code == "/ESH7"
    assert env.rt._front("/ES", date(2026, 12, 14)).code == "/ESZ6"


def test_band_roll_days_comes_from_config(monkeypatch):
    env = FEnv(monkeypatch, futures={**fc.DEFAULTS["futures"],
                                     "gamma": "collect", "band_roll_days": 8})
    assert env.rt._front("/ES", date(2026, 12, 14)).code == "/ESH7"


def test_band_roll_days_default_is_zero():
    assert fc.DEFAULTS["futures"]["band_roll_days"] == 0


# -- 6. midnight -------------------------------------------------------------

def test_the_midnight_slot_is_served_from_the_held_band(monkeypatch):
    env = FEnv(monkeypatch)
    clock = {"now": datetime(2026, 12, 21, 23, 55, tzinfo=CT)}
    env.rt._today = lambda: clock["now"].date()
    env.rt._now_ct = lambda: clock["now"]
    env.warm_up()                       # Monday 23:55: Tuesday's session
    assert env.rt.subs._get("/ES").day == date(2026, 12, 22)
    _es = {"symbol": "/ES", "contractType": "ALL", "range": "ALL"}
    env.rt.chains(dict(_es), "t", None)
    # 00:00 Tuesday: the calendar day moved, the session did not, and the
    # collection's request can come before the minute's tick.
    clock["now"] = datetime(2026, 12, 22, 0, 0, tzinfo=CT)
    served = env.rt.chains(dict(_es), "t", None)
    assert served.data["callExpDateMap"]


# -- 7. no front contract in a good answer -----------------------------------

def test_instruments_with_no_front_wait_out_the_backoff(monkeypatch):
    env = FEnv(monkeypatch)
    empty = copy.deepcopy(INSTR)
    empty["data"]["items"] = []
    env.rt._get_instruments = lambda s: env.instr_calls.append(s) or empty
    for _ in range(3):
        assert env.rt._front("/ES", TODAY) is None
        env.clock.t += 10.0
    assert env.instr_calls == ["/ES"]
    env.clock.t += 60.0
    env.rt._front("/ES", TODAY)
    assert env.instr_calls == ["/ES", "/ES"]


def test_a_found_front_clears_the_backoff(monkeypatch):
    env = FEnv(monkeypatch)
    empty = copy.deepcopy(INSTR)
    empty["data"]["items"] = []
    answers = [empty, INSTR]
    env.rt._get_instruments = lambda s: answers.pop(0)
    assert env.rt._front("/ES", TODAY) is None
    env.clock.t += 61.0
    assert env.rt._front("/ES", TODAY) is not None
    assert "/ES" not in env.rt._instr_fail


def test_fixture_sanity():
    assert json.loads(json.dumps(futures_cfg()))["futures"]["gamma"] == "collect"


# -- Ruling L: the band's contract follows the FUTURES SESSION ----------------
# The expiring contract keeps the band for its whole expiry session (Thu 17:00
# -> Fri 16:00), and the band rolls at the next session's start (Fri 17:00), not
# at the calendar midnight.

def _band_at(monkeypatch, when, streamer):
    env = FEnv(monkeypatch, futures={**fc.DEFAULTS["futures"],
                                     "gamma": "collect"})
    env.rt._today = lambda: when.date()
    env.rt._now_ct = lambda: when
    env.rt.tick_once()
    env.feed.book.apply("Trade", {"eventSymbol": streamer, "price": PRICE,
                                  "dayVolume": 10}, env.clock())
    env.rt.tick_once()
    return env


@pytest.mark.parametrize("when, code, streamer, session", [
    (datetime(2026, 12, 16, 12, 0, tzinfo=CT), "/ESZ6", "/ESZ26:XCME", date(2026, 12, 16)),
    (datetime(2026, 12, 17, 18, 0, tzinfo=CT), "/ESZ6", "/ESZ26:XCME", date(2026, 12, 18)),
    (datetime(2026, 12, 18, 10, 0, tzinfo=CT), "/ESZ6", "/ESZ26:XCME", date(2026, 12, 18)),
    (datetime(2026, 12, 18, 17, 30, tzinfo=CT), "/ESH7", STREAMER, date(2026, 12, 21)),
])
def test_band_contract_follows_the_futures_session(monkeypatch, when, code,
                                                   streamer, session):
    env = _band_at(monkeypatch, when, streamer)
    st = env.rt.subs._get("/ES")
    assert st is not None and st.code == code
    # price and options from the same Front: every held option is on it
    assert st.contracts and {c.underlying for c in st.contracts} == {code}
    kept = env.rt._fronts["/ES"]
    assert kept[0] == session, "the front is kept per futures session"
    assert kept[1].code == code


def test_band_contract_on_a_date_away_from_expiry(monkeypatch):
    """A sanity date far from any expiry (and on the spring DST change, which
    the session dating ignores): Sunday 2027-03-14 18:00 is session 03-15,
    front /ESH7. The recorded options do not reach March, so only the front
    and its key are checked."""
    env = _band_at(monkeypatch, datetime(2027, 3, 14, 18, 0, tzinfo=CT),
                   STREAMER)
    assert env.rt.subs._get("/ES").code == "/ESH7"
    kept = env.rt._fronts["/ES"]
    assert kept[0] == date(2027, 3, 15) and kept[1].code == "/ESH7"


def test_the_calendar_midnight_does_not_roll_the_band(monkeypatch):
    """Thu 23:59 -> Fri 00:01 of the expiry session: the same front, no new
    instruments fetch."""
    env = _band_at(monkeypatch, datetime(2026, 12, 17, 23, 59, tzinfo=CT),
                   "/ESZ26:XCME")
    fetches = []
    orig = env.rt._get_instruments
    env.rt._get_instruments = lambda s: fetches.append(s) or orig(s)
    after = datetime(2026, 12, 18, 0, 1, tzinfo=CT)
    env.rt._today = lambda: after.date()
    env.rt._now_ct = lambda: after
    env.rt.tick_once()
    assert env.rt.subs._get("/ES").code == "/ESZ6"
    assert fetches == []


def test_known_limit_expiry_day_hour_after_settle_is_refused(monkeypatch):
    """The documented known-limit hour, pinned at the shipped band_roll_days 0:
    on the quarterly expiry session after ``settle_time`` (Fri 2026-12-18
    15:30 CT) the /ESZ6 band holds no options, so /ES is refused with a plain
    503 reason. Changing that hour must be a deliberate change to this test."""
    import market_store as ms
    env = _band_at(monkeypatch, datetime(2026, 12, 18, 15, 30, tzinfo=CT),
                   "/ESZ26:XCME")
    assert env.rt.subs._get("/ES").code == "/ESZ6"
    with pytest.raises(ms.UpstreamError) as exc:
        env.rt.chains({"symbol": "/ES", "contractType": "ALL",
                       "range": "ALL"}, "t", None)
    assert exc.value.status_code == 503
    assert exc.value.detail["reason"].startswith("not warm")
