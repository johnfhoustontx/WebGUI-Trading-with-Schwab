"""Schwab's bad-Greeks rule (final review F3): only the failover symbols count,
and only ``[health] bad_greeks_chains`` bad chains in a row mark Schwab down."""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import feed_health as fh  # noqa: E402

CFG = {"schwab_fail_streak": 5, "bad_greeks_pct": 50, "bad_greeks_chains": 2}
FAILOVER = {"$SPX", "SPY"}


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


def chain(sym, bad, n=10):
    calls = {f"{100 + i}.0": [{"gamma": -999.0 if i < bad else 0.02}] for i in range(n)}
    return {"symbol": sym, "callExpDateMap": {"2026-12-19:1": calls},
            "putExpDateMap": {}}


def health(cfg=CFG):
    return fh.SchwabHealth(cfg, clock=Clock(),
                           counts_greeks=lambda s: s in FAILOVER)


def test_thin_watchlist_chain_never_marks_schwab_down():
    h = health()
    for _ in range(10):
        h.record_chain(True, status=200, chain=chain("ZZZZ", 9))
    assert not h.down()
    assert h.bad_greeks_events() == 0


def test_one_bad_failover_chain_is_not_down():
    h = health()
    h.record_chain(True, status=200, chain=chain("$SPX", 9))
    assert not h.down()
    assert h.bad_greeks_events() == 1


def test_two_bad_failover_chains_in_a_row_is_down():
    h = health()
    h.record_chain(True, status=200, chain=chain("$SPX", 9))
    h.record_chain(True, status=200, chain=chain("SPY", 9))
    assert h.down()
    assert "SPY" in h.reason()
    assert h.bad_greeks_events() == 2


def test_good_failover_chain_clears_the_run_and_the_reason():
    h = health()
    h.record_chain(True, status=200, chain=chain("$SPX", 9))
    h.record_chain(True, status=200, chain=chain("$SPX", 0))
    h.record_chain(True, status=200, chain=chain("$SPX", 9))
    assert not h.down()
    h.record_chain(True, status=200, chain=chain("$SPX", 9))
    assert h.down()
    h.record_chain(True, status=200, chain=chain("SPY", 0))
    assert not h.down()


def test_good_chain_of_an_uncounted_symbol_does_not_clear_greeks():
    h = health()
    h.record_chain(True, status=200, chain=chain("$SPX", 9))
    h.record_chain(True, status=200, chain=chain("$SPX", 9))
    assert h.down()
    h.record_chain(True, status=200, chain=chain("ZZZZ", 0))
    assert h.down()


def test_symbol_argument_wins_over_the_chain_field():
    h = health()
    for _ in range(2):
        h.record_chain(True, status=200, chain=chain("", 9), symbol="$SPX")
    assert h.down()


def test_bad_greeks_chains_from_config_and_floored():
    h = health({**CFG, "bad_greeks_chains": 3})
    for _ in range(2):
        h.record_chain(True, status=200, chain=chain("$SPX", 9))
    assert not h.down()
    h.record_chain(True, status=200, chain=chain("$SPX", 9))
    assert h.down()
    h = health({**CFG, "bad_greeks_chains": 0})
    h.record_chain(True, status=200, chain=chain("$SPX", 9))
    assert h.down()


def test_default_is_two_chains():
    h = fh.SchwabHealth({}, clock=Clock(), counts_greeks=lambda s: True)
    h.record_chain(True, status=200, chain=chain("SPY", 9))
    assert not h.down()
    h.record_chain(True, status=200, chain=chain("SPY", 9))
    assert h.down()


def test_record_token_is_gone():
    assert not hasattr(fh.SchwabHealth, "record_token")
