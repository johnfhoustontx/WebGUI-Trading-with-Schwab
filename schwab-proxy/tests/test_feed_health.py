"""Feed health: when Schwab or tastytrade counts as down."""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import feed_health as fh  # noqa: E402

CFG = {"schwab_fail_streak": 5, "bad_greeks_pct": 50,
       "tasty_grace_sec": 60, "tasty_stale_sec": 30}


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


def chain(n, bad):
    """n call contracts, the first `bad` with gamma -999."""
    calls = {f"{100 + i}.0": [{"gamma": -999.0 if i < bad else 0.02}] for i in range(n)}
    return {"symbol": "SPY", "callExpDateMap": {"2026-12-19:1": calls},
            "putExpDateMap": {}}


def schwab(**kw):
    kw.setdefault("counts_greeks", lambda s: True)
    return fh.SchwabHealth(CFG, clock=Clock(), **kw)


def test_429_is_not_a_failure():
    h = schwab()
    for _ in range(20):
        h.record_chain(False, status=429, chain=None)
    assert not h.down()


def test_five_5xx_in_a_row_is_down():
    h = schwab()
    for _ in range(4):
        h.record_chain(False, status=503, chain=None)
    assert not h.down()
    h.record_chain(False, status=None, chain=None)  # timeout
    assert h.down()
    assert h.reason()


def test_4xx_is_not_an_outage():
    h = schwab()
    for _ in range(10):
        h.record_chain(False, status=400, chain=None)
    assert not h.down()


def test_success_resets_streak():
    h = schwab()
    for _ in range(4):
        h.record_chain(False, status=500, chain=None)
    h.record_chain(True, status=200, chain=chain(10, 0))
    for _ in range(4):
        h.record_chain(False, status=500, chain=None)
    assert not h.down()


def test_some_bad_greeks_is_not_down():
    h = schwab()
    h.record_chain(True, status=200, chain=chain(10, 1))
    assert not h.down()


def test_majority_bad_greeks_is_down():
    h = schwab()
    h.record_chain(True, status=200, chain=chain(10, 6))
    h.record_chain(True, status=200, chain=chain(10, 6))
    assert h.down()
    assert "60%" in h.reason() and "SPY" in h.reason()
    h.record_chain(True, status=200, chain=chain(10, 0))
    assert not h.down()


def test_missing_and_nonfinite_gamma_count_as_bad():
    h = schwab()
    c = {"symbol": "QQQ", "callExpDateMap": {"d": {
        "1.0": [{}], "2.0": [{"gamma": float("nan")}], "3.0": [{"gamma": 0.1}]}},
        "putExpDateMap": {}}
    h.record_chain(True, status=200, chain=c)
    h.record_chain(True, status=200, chain=c)
    assert h.down()


def test_empty_chain_changes_nothing():
    h = schwab()
    h.record_chain(True, status=200, chain=chain(10, 6))
    h.record_chain(True, status=200, chain=chain(10, 6))
    h.record_chain(True, status=200, chain={"symbol": "SPY", "callExpDateMap": {},
                                            "putExpDateMap": {}})
    assert h.down()


def test_healthy_since():
    clock = Clock(500.0)
    h = fh.SchwabHealth(CFG, clock=clock)
    assert h.healthy_since() == 500.0
    clock.t = 600.0
    for _ in range(5):
        h.record_chain(False, status=500, chain=None)
    assert h.healthy_since() is None
    clock.t = 700.0
    h.record_chain(True, status=200, chain=chain(10, 0))
    assert h.healthy_since() == 700.0


def test_config_values_floored():
    h = fh.SchwabHealth({"schwab_fail_streak": 0, "bad_greeks_pct": 0.0}, clock=Clock())
    h.record_chain(False, status=500, chain=None)
    assert h.down()
    t = fh.TastyHealth({"tasty_grace_sec": 0, "tasty_stale_sec": 0.0},
                       lambda: OK_AUTH, lambda: conn(True), lambda: {},
                       in_session=lambda: True, clock=Clock())
    assert t._grace == 1 and t._stale == 1


OK_AUTH = {"ok": True, "reason": None, "failures": 0, "next_try_in_sec": 0.0}


def conn(connected):
    return {"connected": connected, "sessions": [], "last_event_at": None}


class Tasty:
    def __init__(self, in_session=True):
        self.clock = Clock(1000.0)
        self.auth = dict(OK_AUTH)
        self.feed = conn(True)
        self.events = {}
        self.session = in_session
        self.h = fh.TastyHealth(CFG, lambda: self.auth, lambda: self.feed,
                                lambda: self.events,
                                in_session=lambda: self.session, clock=self.clock)

    def down(self, t):
        self.clock.t = t
        return self.h.down(t)


def test_tasty_disconnected_inside_grace_is_up():
    t = Tasty()
    assert not t.down(1000.0)
    t.feed = conn(False)
    assert not t.down(1050.0)
    assert t.down(1061.0)
    assert "disconnected" in t.h.reason()
    t.feed = conn(True)
    assert not t.down(1070.0)


def test_tasty_auth_not_ok_is_down():
    t = Tasty()
    t.auth = {"ok": False, "reason": "login rejected (HTTP 401)",
              "failures": 2, "next_try_in_sec": 30.0}
    assert t.down(1001.0)
    assert "login rejected" in t.h.reason()


def test_tasty_stale_symbol_is_down_only_in_session():
    t = Tasty(in_session=True)
    t.down(1000.0)
    t.events = {"SPY": 1100.0, "QQQ": 1100.0}
    assert not t.down(1120.0)
    t.events = {"SPY": 1100.0, "QQQ": 1080.0}
    assert t.down(1131.0)
    assert "QQQ" in t.h.reason() and "51 s" in t.h.reason()
    t.session = False
    assert not t.down(1131.0)


def test_new_symbol_without_events_is_not_stale_during_grace():
    t = Tasty()
    t.events = {"SPY": None}
    assert not t.down(1000.0)
    assert not t.down(1055.0)
    assert t.down(1061.0)
    assert "SPY" in t.h.reason()


def test_tasty_healthy_since():
    t = Tasty()
    t.down(1000.0)
    assert t.h.healthy_since() == 1000.0
    t.auth = {"ok": False, "reason": "bad", "failures": 1, "next_try_in_sec": 1.0}
    t.down(1010.0)
    assert t.h.healthy_since() is None
    t.auth = dict(OK_AUTH)
    t.down(1020.0)
    assert t.h.healthy_since() == 1020.0
