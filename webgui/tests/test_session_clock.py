"""The session countdown, which sits in the app header beside the MARKET OPEN /
CLOSED pill since 2026-11-30 (it was the first tile of the Desk's top strip).
"""
import datetime
import inspect
from zoneinfo import ZoneInfo

from pages import session_clock as SC

CT = ZoneInfo("America/Chicago")


def _labels(build):
    from nicegui import ui
    before = set(ui.context.client.elements)
    with ui.card():
        out = build()
    made = [e for k, e in ui.context.client.elements.items() if k not in before]
    return out, made


def test_it_counts_to_the_close_in_session_and_to_the_open_outside_it():
    assert SC.countdown_facts(datetime.datetime(2026, 8, 19, 12, 0, 30,
                                                tzinfo=CT)) == {
        "label": "TO CLOSE", "text": "2:59:30", "state": "to_close"}
    assert SC.countdown_facts(datetime.datetime(2026, 8, 19, 7, 0,
                                                tzinfo=CT)) == {
        "label": "TO OPEN", "text": "1:30:00", "state": "to_open"}


def test_hours_are_not_wrapped_at_a_day():
    """A Friday-evening countdown to Monday's open is 65 hours."""
    assert SC.hms(65 * 3600 + 61) == "65:01:01"
    assert SC.hms(-5) == "0:00:00" and SC.hms(None) == "0:00:00"


def test_mount_draws_a_caption_and_a_figure_that_are_already_filled_in():
    (caption, value), made = _labels(SC.mount)
    assert caption.text in SC.COUNTDOWN_LABELS.values()
    assert value.text != SC.DASH and value.text.count(":") == 2
    assert "tabular-nums" in SC.VALUE          # the digits must not jitter
    # One timer, on a one-second tick.
    from nicegui import ui
    timers = [e for e in made if isinstance(e, ui.timer)]
    assert len(timers) == 1 and timers[0].interval == 1.0


def test_a_failed_first_read_leaves_a_dash_and_never_breaks_the_header(
        monkeypatch):
    def _boom(_now):
        raise RuntimeError("calendar unreadable")

    monkeypatch.setattr(SC, "countdown_facts", _boom)
    (caption, value), _made = _labels(SC.mount)
    assert value.text == SC.DASH


def test_the_app_header_mounts_it_beside_the_market_pill():
    import frame   # the app's header moved to frame.py (2026-12-04)
    src = inspect.getsource(frame)
    mount = src.index("session_clock.mount()")
    pill = src.index("            mount_market_pill()")
    assert 0 < pill - mount < 200, "the countdown is not next to the pill"
    assert src.count("session_clock.mount()") == 1


def test_the_tick_is_guarded_against_a_deleted_client():
    """A header timer outlives a tab that navigated away."""
    src = inspect.getsource(SC.mount)
    assert "@guard" in src
