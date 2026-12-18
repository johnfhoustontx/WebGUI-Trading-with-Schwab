"""Router fixes from the final review: F1 (what tastytrade can answer), F2
(decisions from the last tick, counted fallbacks), F6 (assignment edits) and
the numeric maxAge rule."""
import logging

from test_feed_router import TODAY, Env, TASTY_OWNED  # noqa: F401 - Env builds the router

WEEK = {"toDate": "2026-12-24"}


def _warm_env():
    e = Env()
    e.subs.warm_set.add("SPY")
    return e


# -- F1 ---------------------------------------------------------------------

def test_no_toDate_goes_to_schwab():
    assert _warm_env().route("SPY", {}) == "schwab"


def test_toDate_inside_window_fits():
    assert _warm_env().route("SPY", {"toDate": "2026-12-25"}) == "tastytrade"


def test_strikeCount_goes_to_schwab():
    e = _warm_env()
    assert e.route("SPY", {**WEEK, "strikeCount": "40"}) == "schwab"
    assert e.route("SPY", {**WEEK, "strikeCount": None}) == "tastytrade"


def test_range_other_than_all_goes_to_schwab():
    e = _warm_env()
    assert e.route("SPY", {**WEEK, "range": "NTM"}) == "schwab"
    assert e.route("SPY", {**WEEK, "range": "all"}) == "tastytrade"
    assert e.route("SPY", {**WEEK, "range": "ALL"}) == "tastytrade"


def test_fromDate_inside_window_fits():
    e = _warm_env()
    assert e.route("SPY", {**WEEK, "fromDate": "2026-12-20"}) == "tastytrade"


def test_deepdive_args_go_to_schwab():
    # services/trade_svc/compute.py _DEEPDIVE_ARGS: no dates, 40 strikes.
    e = _warm_env()
    assert e.route("SPY", {"strikeCount": 40}) == "schwab"


def test_bad_toDate_goes_to_schwab():
    assert _warm_env().route("SPY", {"toDate": "soon"}) == "schwab"


# -- maxAge by number ---------------------------------------------------------

def test_max_age_zero_by_number_needs_fresh():
    e = _warm_env()
    assert e.route("SPY", max_age="0.0") == "schwab"
    assert e.route("SPY", max_age=0) == "schwab"
    e.subs.fresh_set.add("SPY")
    assert e.route("SPY", max_age="0.0") == "tastytrade"


def test_positive_max_age_checks_the_chain_age():
    e = _warm_env()
    asked = []
    e.subs.fresh = lambda sym, now, sec: asked.append(sec) or sec >= 30
    assert e.route("SPY", max_age="10") == "schwab"
    assert e.route("SPY", max_age="45") == "tastytrade"
    assert asked == [10.0, 45.0]


def test_non_numeric_max_age_is_ignored():
    e = _warm_env()
    assert e.route("SPY", max_age="soon") == "tastytrade"
    assert e.route("SPY", max_age="-5") == "tastytrade"


# -- F2 -----------------------------------------------------------------------

def test_tasty_blip_between_ticks_does_not_move_a_symbol():
    e = _warm_env()
    e.tick()
    e.th.is_down = True          # a blip seen by no tick
    assert e.route("SPY") == "tastytrade"
    e.th.is_down = False
    e.tick()
    assert e.r.state()["fallbacks"] == {}


def test_schwab_blip_between_ticks_does_not_move_a_symbol():
    e = Env()
    e.tick()
    e.sh.is_down = True
    assert e.route("IWM") == "schwab"


def test_fallback_is_counted_and_warned_once_per_tick(caplog):
    e = _warm_env()
    # Spend SPY's switches so the router cannot move it off tastytrade.
    for _ in range(2):
        e.th.is_down = True
        e.tick()
        e.th.is_down = False
        e.th.since = 0.0
        e.tick(advance=16 * 60)
    e.th.is_down = True
    e.tick()
    assert e.r.state()["owners"]["SPY"] == "tastytrade"
    with caplog.at_level(logging.WARNING, logger="feed_router"):
        assert e.route("SPY") == "schwab"
        assert e.route("SPY") == "schwab"
    assert e.r.state()["fallbacks"]["SPY"] == 2
    assert caplog.text.count("fallback") == 1
    caplog.clear()
    e.tick()
    with caplog.at_level(logging.WARNING, logger="feed_router"):
        e.route("SPY")
    assert caplog.text.count("fallback") == 1
    assert e.r.state()["fallbacks"]["SPY"] == 3


def test_schwab_owned_fallback_to_tasty_is_counted():
    e = Env()
    e.tick()
    e.subs.warm_set.add("QQQ")
    e.sh.is_down = True
    e.r._counts = {"QQQ": 99}  # noqa: SLF001 - cap spent: the owner stays Schwab
    e.tick()
    assert e.r.state()["owners"].get("QQQ") == "schwab"
    assert e.route("QQQ") == "tastytrade"
    assert e.r.state()["fallbacks"] == {"QQQ": 1}


def test_fallbacks_reset_on_a_new_day():
    e = Env()
    e.tick()
    e.subs.warm_set.add("QQQ")
    e.sh.is_down = True
    e.r._counts = {"QQQ": 99}  # noqa: SLF001
    e.tick()
    e.route("QQQ")
    assert e.r.state()["fallbacks"]
    e.day = date_next()
    e.tick()
    assert e.r.state()["fallbacks"] == {}


def date_next():
    from datetime import timedelta
    return TODAY + timedelta(days=1)


# -- F6 -----------------------------------------------------------------------

def test_assignment_change_moves_without_a_switch(caplog):
    e = Env()
    e.tick()
    assert e.route("IWM") == "schwab"
    TASTY_OWNED.add("IWM")
    try:
        e.subs.warm_set.add("IWM")
        with caplog.at_level(logging.INFO, logger="feed_router"):
            e.tick()
        assert e.r.state()["owners"]["IWM"] == "tastytrade"
        assert e.events == []
        assert e.r.state()["switches"].get("IWM", 0) == 0
        assert "assignment changed" in caplog.text
        assert e.route("IWM") == "tastytrade"
    finally:
        TASTY_OWNED.discard("IWM")
    e.tick()
    assert e.r.state()["owners"]["IWM"] == "schwab"
    assert e.events == []
    assert "IWM" in e.subs.released


def test_assignment_change_of_a_failed_over_symbol_is_not_a_move():
    e = _warm_env()
    e.th.is_down = True
    e.tick()                      # SPY: tastytrade -> schwab (failover)
    assert len(e.events) == 1
    TASTY_OWNED.discard("SPY")
    try:
        e.th.is_down = False
        e.th.since = 0.0
        e.tick(advance=16 * 60)
        assert e.r.state()["owners"]["SPY"] == "schwab"
        assert len(e.events) == 1     # no "recovered" switch back
    finally:
        TASTY_OWNED.add("SPY")
