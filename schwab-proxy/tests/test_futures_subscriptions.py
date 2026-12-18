import json
import logging
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import chain_subscriptions as cs  # noqa: E402
import tasty_futures as tf  # noqa: E402
from test_chain_subscriptions import Clock, FakeFeed  # noqa: E402

FIX = Path(__file__).parent / "fixtures" / "tasty"
TODAY = date(2026, 12, 18)
NESTED = json.loads((FIX / "nested_futures_ES.json").read_text())
FRONT = tf.Front("/ES", "/ESH7", "/ESH27:XCME", 50.0)
UNDER = {("Quote", "/ESH27:XCME"), ("Trade", "/ESH27:XCME"),
         ("Summary", "/ESH27:XCME")}


def _make(feed=None, getter=None, days=14):
    feed = feed or FakeFeed()
    calls = []

    def get_nested(sym):
        calls.append(sym)
        return NESTED

    return cs.ChainSubscriptions(feed, getter or get_nested, days=days,
                                 clock=Clock()), feed, calls


def _strikes(subs):
    return {c.strike for c in subs.contracts("/ES")}


def test_band_waits_for_a_price():
    subs, feed, calls = _make()
    assert subs.ensure_futures("/ES", TODAY, FRONT, None) is False
    assert feed.held == UNDER and calls == []
    assert subs.band_centre("/ES") is None
    assert subs.underlying_streamer("/ES") == "/ESH27:XCME"


def test_band_subscribes_strikes_inside_band():
    subs, feed, _ = _make()
    assert subs.ensure_futures("/ES", TODAY, FRONT, None) is False
    assert subs.ensure_futures("/ES", TODAY, FRONT, 7370.0) is True
    assert subs.band_centre("/ES") == 7370.0
    got = _strikes(subs)
    assert 100.0 not in got and 7370.0 in got and 7340.0 in got
    for c in subs.contracts("/ES"):
        assert ("Greeks", c.streamer_symbol) in feed.held
    assert UNDER <= feed.held


def test_band_recentres_after_move():
    subs, feed, calls = _make()
    subs.ensure_futures("/ES", TODAY, FRONT, 7370.0)
    n = len(feed.subs)
    assert subs.ensure_futures("/ES", TODAY, FRONT, 7380.0) is True  # <2%
    assert len(feed.subs) == n and subs.band_centre("/ES") == 7370.0
    # 7370 -> 7600 is +3.1%: re-cut around the new price from the day's pool
    assert subs.ensure_futures("/ES", TODAY, FRONT, 7750.0) is True
    assert subs.band_centre("/ES") == 7750.0
    assert calls == ["/ES"]
    assert 7340.0 not in _strikes(subs) and 7400.0 in _strikes(subs)
    assert feed.unsubs and feed.unsubs[-1]  # what left the band was dropped
    held_opts = {s for _, s in feed.held if s != "/ESH27:XCME"}
    assert held_opts == {c.streamer_symbol for c in subs.contracts("/ES")}


def test_bad_thresholds_fall_back(monkeypatch):
    monkeypatch.setattr(cs.feeds_config, "section",
                        lambda n: {"band_pct": 0, "recentre_pct": 0})
    subs, feed, _ = _make()
    subs.ensure_futures("/ES", TODAY, FRONT, 7370.0)
    n = len(feed.subs)
    subs.ensure_futures("/ES", TODAY, FRONT, 7372.0)  # 0.03% < default 2%
    assert len(feed.subs) == n and 7340.0 in _strikes(subs)


def test_band_all_or_nothing_when_full(caplog):
    feed = FakeFeed(limit=5)
    subs, _, _ = _make(feed=feed)
    with caplog.at_level(logging.WARNING, logger="chain_subscriptions"):
        assert subs.ensure_futures("/ES", TODAY, FRONT, 7370.0) is False
    assert any("/ES" in r.getMessage() for r in caplog.records)
    assert subs.contracts("/ES") == []
    assert feed.held == set()


def test_roll_moves_subscriptions():
    subs, feed, _ = _make()
    subs.ensure_futures("/ES", TODAY, FRONT, 7370.0)
    old = {c.streamer_symbol for c in subs.contracts("/ES")}
    new_front = tf.Front("/ES", "/ESM7", "/ESM27:XCME", 50.0)
    # /ESM7 has no options in the fixture: nothing to hold, old ones gone
    assert subs.ensure_futures("/ES", TODAY, new_front, 7370.0) is False
    held = {s for _, s in feed.held}
    assert not (old & held)
    assert "/ESH27:XCME" not in held and "/ESM27:XCME" in held


def test_nested_failure_backs_off_for_futures():
    def boom(sym):
        raise RuntimeError("down")

    subs, feed, _ = _make(getter=boom)
    assert subs.ensure_futures("/ES", TODAY, FRONT, 7370.0) is False
    assert subs.ensure_futures("/ES", TODAY, FRONT, 7370.0) is False
    assert feed.subs == []


NEXT = date(2026, 12, 19)


def test_no_price_on_a_new_day_does_not_serve_the_old_band():
    subs, feed, _ = _make()
    subs.ensure_futures("/ES", TODAY, FRONT, 7370.0)
    assert subs.ensure_futures("/ES", TODAY, FRONT, None) is True
    assert subs.ensure_futures("/ES", NEXT, FRONT, None) is False
    assert subs.band_centre("/ES") == 7370.0 and subs.contracts("/ES")


def test_new_day_with_a_price_refetches_and_recuts():
    subs, feed, calls = _make()
    subs.ensure_futures("/ES", TODAY, FRONT, 7370.0)
    assert subs.ensure_futures("/ES", NEXT, FRONT, 7371.0) is True
    assert calls == ["/ES", "/ES"] and subs.band_centre("/ES") == 7371.0


def test_roll_with_no_price_drops_old_options():
    subs, feed, _ = _make()
    subs.ensure_futures("/ES", TODAY, FRONT, 7370.0)
    new_front = tf.Front("/ES", "/ESM7", "/ESM27:XCME", 50.0)
    assert subs.ensure_futures("/ES", TODAY, new_front, None) is False
    assert {s for _, s in feed.held} == {"/ESM27:XCME"}


def test_refused_recentre_keeps_serving_the_old_band(caplog, monkeypatch):
    subs, feed, _ = _make()
    monkeypatch.setattr(cs.feeds_config, "section",
                        lambda n: {"band_pct": 0.2, "recentre_pct": 2})
    subs.ensure_futures("/ES", TODAY, FRONT, 7370.0)
    monkeypatch.setattr(cs.feeds_config, "section",
                        lambda n: {"band_pct": 5, "recentre_pct": 2})
    old = {c.streamer_symbol for c in subs.contracts("/ES")}
    feed.limit = 0
    with caplog.at_level(logging.WARNING, logger="chain_subscriptions"):
        assert subs.ensure_futures("/ES", TODAY, FRONT, 7750.0) is True
    assert any("off-centre" in r.getMessage() for r in caplog.records)
    assert subs.band_centre("/ES") == 7370.0
    assert {c.streamer_symbol for c in subs.contracts("/ES")} == old
    # inside the refusal backoff the old band is still served
    assert subs.ensure_futures("/ES", TODAY, FRONT, 7750.0) is True
    subs._clock.t += 10_000
    feed.limit = None
    assert subs.ensure_futures("/ES", TODAY, FRONT, 7750.0) is True
    assert subs.band_centre("/ES") == 7750.0


def test_empty_band_is_a_failure():
    subs, feed, _ = _make()
    assert subs.ensure_futures("/ES", TODAY, FRONT, 9000.0) is False
    assert subs.contracts("/ES") == [] and feed.held == set()
