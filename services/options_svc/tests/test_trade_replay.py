"""One fixed exit rule replayed over a trade's recorded marks."""
from services.options_svc import trade_replay as tr


def _run(path, close=0.0, reason="EXPIRED", held=600.0):
    return tr.replay(path, close, reason, held, target=0.25, stop=1.0, min_hold=30)


def test_target_before_stop_is_a_win():
    out = _run([0.1, 0.3, -1.5], close=-1.5)
    assert (out.y, out.end, out.how) == (1, 1, "target")


def test_stop_before_target_is_a_loss():
    out = _run([-0.2, -1.0, 0.6], close=0.6)
    assert (out.y, out.end, out.how) == (0, 1, "stop")


def test_neither_line_takes_the_close():
    assert (_run([0.1, 0.2], close=1.0).y, _run([0.1, 0.2], close=-0.4).y) == (1, 0)
    assert _run([0.1, 0.2], close=1.0).end == 2


def test_an_unreadable_close_is_not_a_loss():
    assert _run([0.1], close=None) is None


def test_a_hand_close_has_no_label():
    assert _run([0.1, 0.3], reason="MANUAL_CLOSE") is None
    assert _run([0.1, 0.3], reason="took profit") is None


def test_a_time_stop_on_the_first_marks_has_no_label():
    assert _run([-0.1], close=-0.1, reason="TIME_STOP", held=10.0) is None
    assert _run([-0.1], close=-0.1, reason="TIME_STOP", held=45.0).y == 0


def test_a_trail_close_counts_when_a_line_was_reached_first():
    assert _run([0.3, 0.15], close=0.15, reason="TRAIL_STOP").y == 1


def test_a_trail_close_before_either_line_is_cut_off_not_lost():
    assert tr.replay([0.3, 0.15], 0.15, "TRAIL_STOP", 600.0, target=0.5, stop=1.0,
                     min_hold=30) is None


def test_a_trade_first_marked_late_has_no_label():
    """Only the end of its life was recorded, so a target on its first mark says
    nothing about what came first."""
    kw = dict(target=0.25, stop=1.0, min_hold=30, first_mark_max=60)
    assert tr.replay([0.9], 0.9, "EXPIRED", 9000.0, first_mark_min=61.0, **kw) is None
    assert tr.replay([0.9], 0.9, "EXPIRED", 9000.0, first_mark_min=60.0, **kw).y == 1
