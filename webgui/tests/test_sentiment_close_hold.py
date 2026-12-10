"""What the Sentiment page says about a reading the service is holding from
the close, and the three things beside it that were wrong on 2026-11-30: the
status line's "Next" time off-hours, the Components popup's sector figure, and
the position size nobody could see.
"""
import datetime as dt
from zoneinfo import ZoneInfo

import bus_client
from pages import console_cards as CARDS
from pages import console_page as CP
from pages import sentiment as S
from test_sentiment import _render_card, _snap, _status_text

CT = ZoneInfo("America/Chicago")
# 20:58 UTC on 2026-11-30 is 14:58 CST: the last reading of that session.
CLOSING_AT = "2026-11-30T20:58:09+00:00"
MON_EVENING = dt.datetime(2026, 11, 30, 16, 0, tzinfo=CT)


def _labels(card):
    from nicegui import ui
    return [e.text for e in card.descendants() if isinstance(e, ui.label)]


def _publish(**extra):
    bus_client.reset()
    payload = {"live": _snap("2026-11-30", 4.76), "composite_at": CLOSING_AT,
               "proxy_up": True,
               "derived": {"size": "0.85x", "bias": "Cautious",
                           "signal": "Bearish", "weights": {"sector_perf": 0.25}}}
    payload.update(extra)
    bus_client.bus().cache_set("cache:sentiment:composite", payload)


# --- the status line ----------------------------------------------------------

def test_a_held_reading_names_its_time_and_promises_no_next_read():
    _publish(held=True, refresh_sec=900)
    text = _status_text(_render_card())
    assert "Closing read 14:58 CT" in text, text
    assert "Next ~" not in text


def test_off_hours_the_next_read_is_fifteen_minutes_out():
    """It added a fixed 2 minutes: "Next ~15:48" at 15:46, for a 16:01 read."""
    _publish(held=False, refresh_sec=900)
    assert "Next ~15:13 CT" in _status_text(_render_card())


def test_in_session_the_next_read_is_two_minutes_out():
    _publish(held=False, refresh_sec=120)
    assert "Next ~15:00 CT" in _status_text(_render_card())


def test_an_older_payload_without_the_field_still_reads_two_minutes():
    _publish()
    assert "Next ~15:00 CT" in _status_text(_render_card())


# --- the cards ----------------------------------------------------------------

def test_a_held_reading_is_dated_on_the_sentiment_and_signals_cards(monkeypatch):
    monkeypatch.setattr(
        CP, "close_note",
        lambda now=None, as_of=None: f"AS OF {as_of}" if as_of else "AT MON CLOSE")
    _publish(held=True)
    labels = _labels(_render_card())
    assert labels.count(f"AS OF {CLOSING_AT}") == 1          # Market Sentiment
    assert any(t.endswith(f"READS · AS OF {CLOSING_AT}") for t in labels)
    assert not any(t.endswith("READS · LIVE") for t in labels)


def test_a_live_reading_says_live_and_keeps_the_scale():
    _publish(held=False)
    labels = _labels(_render_card())
    assert any(t.endswith("READS · LIVE") for t in labels)
    assert "SCALE 0—100" in labels


def test_signals_meta_wording():
    assert CARDS.signals_meta(4) == "4 READS · LIVE"
    assert CARDS.signals_meta(4, "AS OF MON 14:58 CT") == \
        "4 READS · AS OF MON 14:58 CT"


def test_the_held_note_is_the_readings_own_time():
    assert CP.close_note(MON_EVENING, as_of=CLOSING_AT) == "AS OF MON 14:58 CT"


# --- half days ----------------------------------------------------------------

def test_after_a_half_days_early_close_the_reading_is_that_days_close():
    """2026-11-27 closed at noon. At 13:00 the note was empty (the calendar's
    regular hours run to 15:00), and the session label still said RTH."""
    one_pm = dt.datetime(2026, 11, 27, 13, 0, tzinfo=CT)
    assert CP.close_note(one_pm) == "AT FRI CLOSE"
    assert CP.session_label(one_pm) != "US EQUITIES · RTH"
    assert CP.close_note(dt.datetime(2026, 11, 27, 11, 0, tzinfo=CT)) == ""
    assert CP.session_label(
        dt.datetime(2026, 11, 27, 11, 0, tzinfo=CT)) == "US EQUITIES · RTH"


# --- the position size --------------------------------------------------------

def _rows(**tile):
    base = {"modifier": "0.85x", "bias": "Leans Bearish",
            "yesterday": "5.50", "change": "-0.83"}
    base.update(tile)
    return {r["key"]: r for r in S.signal_tile_rows(base, 5.5)}


def test_the_bias_tile_states_the_position_size():
    rows = _rows()
    assert rows["bias"]["descriptor"] == "POSITION SIZE 0.85x"
    assert rows["momentum"]["descriptor"] == "3-SESSION CHANGE"   # no change given


def test_no_band_is_no_size():
    for absent in ("—", "", None):
        assert _rows(modifier=absent)["bias"]["descriptor"] == "MARKET DIRECTION"


def test_the_size_does_not_leak_into_the_shared_tile_definitions():
    _rows()
    assert S.SIGNAL_TILE_DEFS[0]["descriptor"] == "MARKET DIRECTION"


def test_the_size_is_on_the_page():
    """Under the Sentiment gauge since the Bias tile went (2026-12-10)."""
    _publish()
    labels = _labels(_render_card())
    i = labels.index("POSITION SIZE")
    assert labels[i + 1] == "0.85x"


# --- the Components popup's sector figure --------------------------------------

def _sector_cell(card):
    """The Value cell on the popup's Sector Performance row."""
    labels = _labels(card)
    return labels[labels.index("Sector Performance") + 1]


def _publish_sectors():
    bus_client.bus().cache_set("cache:sentiment:sectors", {
        "sector": {"dual": {"interp": "x"}}, "sector_at": CLOSING_AT,
        "summary": {"wpct": 0.67, "score": 6.67}})


def test_the_popup_shows_the_move_the_score_was_read_from():
    """+0.67% (the hourly sectors view, scored 6.67) sat beside a live 6.11."""
    _publish(derived={"weights": {"sector_perf": 0.25}, "sector_value": 0.41})
    _publish_sectors()
    assert _sector_cell(_render_card()) == "+0.41%"


def test_no_live_figure_is_a_dash_not_the_older_one():
    _publish(derived={"weights": {"sector_perf": 0.25}, "sector_value": None})
    _publish_sectors()
    assert _sector_cell(_render_card()) == "—"


def test_a_payload_from_before_the_field_keeps_the_sectors_view_figure():
    _publish(derived={"weights": {"sector_perf": 0.25}})
    _publish_sectors()
    assert _sector_cell(_render_card()) == "+0.67%"
