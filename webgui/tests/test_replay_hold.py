"""The hold on repaints while a reader watches a replay. Pure: the clock is
passed in."""
from pages.options import net_prem_config
from pages.options.replay_hold import HOLD_SEC, ReplayHold


def test_a_held_repaint_is_painted_on_off():
    hold = ReplayHold()
    hold.start(100)
    assert hold.defer(101) and hold.due
    assert hold.stop() is True
    assert not hold.due and not hold.active(102)


def test_the_hold_expires():
    hold = ReplayHold()
    hold.start(100)
    assert hold.active(100 + HOLD_SEC - 0.1)
    assert hold.defer(105)
    assert not hold.overdue(105)
    assert not hold.active(100 + HOLD_SEC)
    assert hold.overdue(100 + HOLD_SEC)
    assert not hold.defer(100 + HOLD_SEC)


def test_a_reader_change_ends_the_hold():
    hold = ReplayHold()
    hold.start(100)
    hold.stop()
    assert not hold.defer(101) and not hold.due


def test_nothing_due_nothing_painted():
    hold = ReplayHold()
    assert hold.stop() is False and not hold.defer(5) and not hold.overdue(5)
    hold.start(100)
    assert hold.stop() is False
    assert not hold.overdue(100 + HOLD_SEC)


def test_a_second_replay_starts_the_clock_again_and_keeps_what_is_due():
    hold = ReplayHold()
    hold.start(100)
    hold.defer(101)
    hold.start(110)
    assert hold.active(100 + HOLD_SEC + 5) and hold.due


def test_the_hold_outlasts_a_replay():
    assert HOLD_SEC == net_prem_config.value("replay", "hold_sec")
    assert net_prem_config.DEFAULTS["replay"]["hold_sec"] > net_prem_config.DEFAULTS["replay"]["play_sec"]
