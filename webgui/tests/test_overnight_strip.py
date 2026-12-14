"""The overnight line on the Desk and the Sentiment page (pages.overnight_strip)."""
import datetime as dt

import pytest

from pages import overnight_strip as OS
from pages.options import theme
from shared import market_calendar as mc

CT = mc.CT


def _ts(*a):
    return int(dt.datetime(*a, tzinfo=CT).timestamp())


NOW = _ts(2026, 12, 10, 3, 2)


def _view(**over):
    return {"active": True, "session": "2026-12-10", "as_of": _ts(2026, 12, 10, 3, 0),
            "since": _ts(2026, 12, 9, 15, 0), "until": _ts(2026, 12, 10, 8, 30),
            "stale_after_sec": 1200, "rolled": False,
            "moves": [{"symbol": "/ES", "pct": -0.716, "at": 1}, {"symbol": "SPY", "pct": 0.2, "at": 1}],
            "range_pct": 0.993, "range_word": "Wide", "nights": 20, "path": "Falling", **over}


# ── when it shows ────────────────────────────────────────────────────────────
@pytest.mark.parametrize("view, now, want", [
    (_view(), NOW, True),
    (_view(), _ts(2026, 12, 10, 8, 29), True),
    (_view(), _ts(2026, 12, 10, 8, 30), False),     # the open, whatever the service says
    (_view(active=False), NOW, False),
    ({"active": False}, NOW, False),
    (None, NOW, False), ("x", NOW, False), (_view(until=None), NOW, False),
])
def test_shown(view, now, want):
    assert OS.shown(view, now) is want


def test_the_stamp_names_the_close_it_is_measured_from():
    assert OS.stamp(_view(), NOW) == "Since Wednesday's close, as of 03:00 CT"


def test_an_old_reading_says_so():
    late = _ts(2026, 12, 10, 3, 30)
    assert OS.stale(_view(), late) is True and OS.stale(_view(), NOW) is False
    assert OS.stamp(_view(), late) == "Since Wednesday's close, as of 03:00 CT. Not current"


# ── what it says ─────────────────────────────────────────────────────────────
def test_each_move_carries_its_sign_and_the_shared_colour():
    assert OS.moves(_view()) == [("/ES", "-0.72%", theme.TXT_NEG), ("SPY", "+0.20%", theme.TXT_POS)]


def test_a_move_with_no_number_is_left_out():
    assert OS.moves(_view(moves=[{"symbol": "/ES", "pct": None}, None, "x"])) == []
    assert OS.moves(_view(moves=None)) == []


def test_the_range_and_its_word():
    assert OS.range_text(_view()) == "Wide, 0.99%"
    assert OS.range_text(_view(range_word=None)) == "0.99%"
    assert OS.range_text(_view(range_pct=None, range_word=None)) == "—"


def test_the_range_hover_gives_the_measured_table_and_says_what_it_is_not():
    tip = OS.range_tip(_view())
    assert "20 nights before it" in tip
    for word, m in OS.MEASURED["words"].items():
        assert f"{word}: {m['day_range']:.2f}% middle day, wider than usual {m['wider']:.0%}" in tip
    assert "not which way" in tip


def test_too_few_nights_says_so_rather_than_a_word():
    assert "too few" in OS.range_tip(_view(range_word=None, nights=4)).lower()


def test_the_path_hover_says_direction_has_not_carried():
    tip = OS.path_tip(_view())
    assert "has not carried" in tip
    assert f"{OS.MEASURED['same_way'][0]} of {OS.MEASURED['same_way'][1]}" in tip


def test_a_roll_night_explains_the_missing_futures_move():
    assert "next contract" in OS.move_tip(_view(rolled=True))
    assert "next contract" not in OS.move_tip(_view())


def test_the_path_takes_no_gain_or_loss_colour():
    """Green or red on Rising / Falling would read as a call on the day."""
    import inspect
    src = inspect.getsource(OS._paint)
    assert "TXT_POS" not in src and "TXT_NEG" not in src


# ── the mount ────────────────────────────────────────────────────────────────
def _mounted(monkeypatch, view, public=False):
    from nicegui import ui

    import bus_client
    import shell
    monkeypatch.setattr(shell, "is_public", lambda: public)
    monkeypatch.setattr(bus_client, "read", lambda v: view)
    monkeypatch.setattr(bus_client, "read_version", lambda v: 1)
    monkeypatch.setattr(OS, "_now", lambda: NOW)
    before = set(ui.context.client.elements)
    root = OS.mount()
    new = [e for k, e in ui.context.client.elements.items() if k not in before]
    return root, [getattr(e, "text", None) for e in new], new


def test_it_draws_the_three_readings(monkeypatch):
    root, texts, _ = _mounted(monkeypatch, _view())
    assert root.visible is True
    for want in ("OVERNIGHT", "/ES", "-0.72%", "Wide, 0.99%", "Falling"):
        assert want in texts


def test_by_day_it_is_mounted_and_hidden(monkeypatch):
    """Mounted, so a page left open into the evening shows it at 20:00."""
    root, texts, _ = _mounted(monkeypatch, {"active": False})
    assert root.visible is False and "Falling" not in texts


@pytest.fixture
def ticking(monkeypatch):
    """A mounted line whose clock, view and version the test moves; ``tick()``."""
    from types import SimpleNamespace

    import bus_client
    import shell
    s = SimpleNamespace(now=NOW, view=_view(), ver=1)
    monkeypatch.setattr(shell, "is_public", lambda: False)
    monkeypatch.setattr(bus_client, "read", lambda v: s.view)
    monkeypatch.setattr(bus_client, "read_version", lambda v: s.ver)
    monkeypatch.setattr(OS, "_now", lambda: s.now)
    monkeypatch.setattr(OS.ui, "timer", lambda sec, fn: setattr(s, "tick", fn))
    s.root = OS.mount()
    s.texts = lambda: [getattr(e, "text", None) for e in s.root.descendants()]
    return s


def test_an_open_page_drops_the_line_at_the_open(ticking):
    """The service may have died at 07:00 and never taken it down."""
    ticking.now = _ts(2026, 12, 10, 8, 30)
    ticking.tick()
    assert ticking.root.visible is False


def test_an_open_page_marks_a_reading_gone_old(ticking):
    ticking.now = _ts(2026, 12, 10, 3, 30)
    ticking.tick()
    assert any(t and "Not current" in t for t in ticking.texts())


def test_an_open_page_follows_a_new_reading(ticking):
    ticking.view, ticking.ver = _view(path="Rising"), 2
    ticking.tick()
    assert "Rising" in ticking.texts() and "Falling" not in ticking.texts()


def test_range_and_path_say_where_they_start():
    assert "17:00" in OS.range_tip(_view()) and "17:00" in OS.path_tip(_view())


def test_the_website_builds_none_of_it(monkeypatch):
    root, _, new = _mounted(monkeypatch, _view(), public=True)
    assert root is None and new == []


def test_both_pages_mount_it():
    import inspect

    from pages import desk, sentiment
    for page in (desk, sentiment):
        assert "overnight_strip.mount()" in inspect.getsource(page.render)
