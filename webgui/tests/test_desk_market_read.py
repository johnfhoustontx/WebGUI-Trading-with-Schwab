"""The Desk's Market read: seven readings, each marked a tailwind, a headwind or
neutral for stocks, from ``cache:market:read``. Since 2026-10-06 it is a dialog
opened from the page header, with a one-line status beside its button.

The service decides each verdict code; this page turns the code into a word and
a fixed colour, and the numbers into a sentence. It computes no verdict itself.
Design: docs/plans/2026-10-05-market-read-scorecard-design.md.
"""
import datetime
import inspect
from zoneinfo import ZoneInfo

import pytest
from pages import desk as d

CT = ZoneInfo("America/Chicago")
MON = "2026-10-05"


def _at(hh, mm, day=MON):
    y, m, dd = (int(x) for x in day.split("-"))
    return datetime.datetime(y, m, dd, hh, mm, tzinfo=CT)


def _ts(hh, mm, day=MON):
    return int(_at(hh, mm, day).timestamp())


def _row(key, verdict, facts, prev=None, **extra):
    return {"key": key, "verdict": verdict, "facts": facts, "prev": prev, **extra}


def _structure_facts(spy_state="headwind"):
    return {"symbols": [
        {"symbol": "SPY", "spot": 774.77, "flip": 770.41, "ceiling": 775.0,
         "room_pct": 0.0297, "mode": "long", "state": spy_state},
        {"symbol": "QQQ", "spot": 755.23, "flip": 750.96, "ceiling": 756.0,
         "room_pct": 0.1020, "mode": "long", "state": "headwind"}]}


def _view(**over):
    view = {
        "date": MON, "ts": _ts(12, 45), "slot": "12:45", "interval_min": 15,
        "next_slot": "13:00", "final": False, "public": True,
        "tally": {"tailwind": 2, "headwind": 2, "neutral": 1, "none": 1},
        "rows": [
            _row("direction", "tailwind", {"spx_pct": 0.69, "ndx_pct": 0.79}),
            _row("breadth", "tailwind", {"advancing": 29, "declining": 6, "share": 29 / 35}),
            _row("structure", "headwind", _structure_facts()),
            _row("volatility", "headwind", {"vix_level": 15.55, "vix_pct": 1.57, "vix1d": 8.49,
                                            "vix3m": 18.04, "spx_pct": 0.69}),
            _row("flow", "neutral", {"call_lean": 1.7, "put_lean": 12.0, "calls": 10,
                                     "puts": 4, "contracts": 14}, estimate=True),
            _row("cross_asset", "none", {"tiles": [
                {"name": "TLT", "pct": -0.92, "state": "on"},
                {"name": "$DXY", "pct": None, "state": None},
                {"name": "HYG", "pct": None, "state": None}], "risk_on": 1, "risk_off": 0}),
        ],
        "history": [{"slot": "12:45", "verdicts": {}}],
    }
    view.update(over)
    return view


def _rows(view=None):
    return {r["key"]: r for r in d.read_rows(view if view is not None else _view())}


# --- words and colours ---------------------------------------------------------

def test_every_verdict_code_has_a_word_and_a_fixed_chip():
    assert d.READ_WORDS == {"tailwind": "Tailwind", "headwind": "Headwind",
                            "neutral": "Neutral", "none": "No reading"}
    assert set(d.READ_CHIPS) == set(d.READ_WORDS)
    # Four codes, four different looks: a missing reading must not wear the
    # neutral chip.
    assert len(set(d.READ_CHIPS.values())) == 4


def test_an_unknown_code_reads_as_no_reading_never_as_neutral():
    view = _view(rows=[_row("direction", "banana", {"spx_pct": 0.1, "ndx_pct": 0.1})])
    (row,) = d.read_rows(view)
    assert row["verdict_word"] == "No reading"
    assert row["chip_class"] == d.READ_CHIPS["none"]


def test_rows_come_in_the_services_order_with_whole_word_questions():
    rows = d.read_rows(_view())
    assert [r["key"] for r in rows] == ["direction", "breadth", "structure",
                                        "volatility", "flow", "cross_asset"]
    assert [r["question"] for r in rows] == ["Direction", "Breadth", "Structure",
                                             "Volatility", "Flow", "Cross-asset"]
    assert [r["verdict_word"] for r in rows] == ["Tailwind", "Tailwind", "Headwind",
                                                 "Headwind", "Neutral", "No reading"]


# --- the reading text ----------------------------------------------------------

def test_direction_reading():
    assert _rows()["direction"]["reading"] == "$SPX +0.69% · $NDX +0.79%"


def test_breadth_reading():
    assert _rows()["breadth"]["reading"] == "29 advancing · 6 declining (82.86%)"


def test_structure_reading_says_where_price_sits_for_each_symbol():
    assert _rows()["structure"]["reading"] == (
        "SPY 0.03% under its ceiling, long gamma · "
        "QQQ 0.10% under its ceiling, long gamma")


def test_structure_reading_for_the_other_cases():
    facts = {"symbols": [
        {"symbol": "SPY", "spot": 760.0, "flip": 765.0, "ceiling": 790.0,
         "room_pct": None, "mode": "short", "state": "headwind"},
        {"symbol": "QQQ", "spot": 757.0, "flip": 750.0, "ceiling": 756.0,
         "room_pct": -0.1321, "mode": "long", "state": "headwind"},
        {"symbol": "IWM", "spot": None, "flip": None, "ceiling": None,
         "room_pct": None, "mode": None, "state": "none"}]}
    row = _rows(_view(rows=[_row("structure", "none", facts)]))["structure"]
    assert row["reading"] == ("SPY below the flip, short gamma · "
                              "QQQ 0.13% above its ceiling, long gamma · IWM —")


def test_volatility_reading():
    assert _rows()["volatility"]["reading"] == (
        "VIX 15.55 (+1.57%) · one-day 8.49 · three-month 18.04")


def test_flow_reading_is_marked_as_an_estimate():
    row = _rows()["flow"]
    assert row["reading"] == "≈ calls +1.70 · puts +12.00 points bought over sold · 14 contracts"
    assert row["estimate"] is True


def test_flow_with_too_few_contracts_says_so():
    view = _view(rows=[_row("flow", "none", {"call_lean": 40.0, "put_lean": None,
                                             "calls": 3, "puts": 0, "contracts": 3},
                            estimate=True)])
    assert _rows(view)["flow"]["reading"] == "≈ 3 contracts flagged, too few to read"


def test_cross_asset_reading_uses_plain_names_and_never_invents_a_number():
    assert _rows()["cross_asset"]["reading"] == (
        "Treasuries -0.92% risk-on · Dollar — · Credit —")


@pytest.mark.parametrize("key", ["direction", "breadth", "structure", "volatility",
                                 "flow", "cross_asset"])
def test_a_row_with_no_facts_prints_a_dash_not_a_zero(key):
    row = _rows(_view(rows=[_row(key, "none", {})]))[key]
    assert "0.00" not in row["reading"] and "0 " not in row["reading"]
    assert row["reading"] in ("—", "≈ —")


def test_structure_on_levels_that_are_not_current_says_so():
    """The service refuses the row when the collector is stale; the page must
    say why, not print a row of dashes the reader has to decode."""
    facts = {"stale": True, "symbols": [
        {"symbol": "SPY", "mode": None, "room_pct": None, "state": "none"},
        {"symbol": "QQQ", "mode": None, "room_pct": None, "state": "none"}]}
    row = _rows(_view(rows=[_row("structure", "none", facts)]))["structure"]
    assert row["reading"] == "Dealer levels are not current"
    assert row["verdict_word"] == "No reading"


def test_flow_with_no_tally_at_all_prints_a_dash_not_zero_contracts():
    """What the SERVICE publishes when the flow view is missing or stale."""
    facts = {"call_lean": None, "put_lean": None, "calls": None, "puts": None,
             "contracts": None}
    row = _rows(_view(rows=[_row("flow", "none", facts, estimate=True)]))["flow"]
    assert row["reading"] == "≈ —"


# --- since the last update ------------------------------------------------------

def test_since_is_first_reading_with_no_previous():
    assert _rows()["direction"]["since"] == "first reading"


def test_since_says_what_the_chip_was_when_it_changed():
    prev = {"verdict": "neutral", "facts": {"spx_pct": 0.10, "ndx_pct": 0.12}}
    view = _view(rows=[_row("direction", "tailwind", {"spx_pct": 0.69, "ndx_pct": 0.79}, prev)])
    assert _rows(view)["direction"]["since"] == "was Neutral"


@pytest.mark.parametrize("key,facts,prev_facts,want", [
    ("direction", {"spx_pct": 0.69, "ndx_pct": 0.79}, {"spx_pct": 0.61, "ndx_pct": 0.7},
     "$SPX +0.08 points"),
    ("direction", {"spx_pct": 0.50, "ndx_pct": 0.79}, {"spx_pct": 0.61, "ndx_pct": 0.7},
     "$SPX -0.11 points"),
    ("breadth", {"advancing": 29, "declining": 6, "share": 0.8},
     {"advancing": 27, "declining": 8, "share": 0.7}, "+2 advancing"),
    ("volatility", {"vix_level": 15.55, "vix_pct": 1.57}, {"vix_level": 15.45, "vix_pct": 0.9},
     "VIX +0.10"),
    ("flow", {"call_lean": 1.7, "put_lean": 12.0, "contracts": 14},
     {"call_lean": 0.5, "put_lean": 9.0, "contracts": 12}, "calls +1.20 points"),
    ("direction", {"spx_pct": 0.69, "ndx_pct": 0.79}, {"spx_pct": 0.69, "ndx_pct": 0.7},
     "unchanged"),
    ("direction", {"spx_pct": 0.69, "ndx_pct": 0.79}, {"spx_pct": None}, "unchanged"),
    ("structure", _structure_facts(), _structure_facts(), "unchanged"),
    ("cross_asset", {"tiles": []}, {"tiles": []}, "unchanged"),
])
def test_since_shows_the_change_in_the_rows_main_number(key, facts, prev_facts, want):
    verdict = "tailwind"
    view = _view(rows=[_row(key, verdict, facts, {"verdict": verdict, "facts": prev_facts})])
    assert _rows(view)[key]["since"] == want


# --- the header ------------------------------------------------------------------

def test_header_for_a_live_reading():
    h = d.read_header(_view(), _at(12, 50))
    assert h["state"] == "live"
    assert h["text"] == "12:45 CT · next 13:00"
    assert h["tally"] == "2 tailwinds · 2 headwinds · 1 neutral · 1 no reading"


def test_the_tally_leaves_out_what_is_zero_and_counts_in_the_singular():
    h = d.read_header(_view(tally={"tailwind": 1, "headwind": 5, "neutral": 0, "none": 0}),
                      _at(12, 50))
    assert h["tally"] == "1 tailwind · 5 headwinds"


def test_header_for_the_close_reading():
    view = _view(slot="15:00", ts=_ts(15, 0), next_slot=None, final=True)
    h = d.read_header(view, _at(17, 30))
    assert (h["state"], h["text"]) == ("close", "15:00 CT · the close")


def test_a_reading_two_intervals_old_in_the_session_is_stale():
    assert d.read_header(_view(), _at(13, 14))["state"] == "live"
    h = d.read_header(_view(), _at(13, 16))
    assert (h["state"], h["text"]) == ("stale", "12:45 CT · not updating")


def test_the_stale_limit_follows_the_readings_own_interval():
    view = _view(interval_min=30, next_slot="13:15")
    assert d.read_header(view, _at(13, 40))["state"] == "live"
    assert d.read_header(view, _at(13, 50))["state"] == "stale"


def test_a_reading_from_another_day_is_stale_and_names_its_day():
    view = _view(date="2026-10-02", slot="15:00", ts=_ts(15, 0, "2026-10-02"),
                 next_slot=None, final=True)
    h = d.read_header(view, _at(8, 0))
    assert (h["state"], h["text"]) == ("stale", "Fri Oct 2 · 15:00 CT")


@pytest.mark.parametrize("view", [None, {}, 5, {"rows": []}, {"date": MON}])
def test_header_with_no_reading_is_waiting(view):
    h = d.read_header(view, _at(12, 50))
    assert h["state"] == "waiting" and h["text"] == "" and h["tally"] == ""


@pytest.mark.parametrize("view", [None, {}, 5, {"rows": 5}, {"rows": [None, 7, "x"]}])
def test_rows_of_a_malformed_view_are_empty(view):
    assert d.read_rows(view) == []


# --- public ------------------------------------------------------------------------

def test_the_public_origin_shows_only_a_view_marked_public(monkeypatch):
    import shell
    monkeypatch.setattr(shell, "is_public", lambda: True)
    assert d.read_view_shown(_view(public=True)) is not None
    assert d.read_view_shown(_view(public=False)) is None
    assert d.read_view_shown(_view(public="true")) is None
    no_flag = _view()
    del no_flag["public"]
    assert d.read_view_shown(no_flag) is None
    monkeypatch.setattr(shell, "is_public", lambda: False)
    assert d.read_view_shown(_view(public=False)) is not None


def _public(monkeypatch, on=True):
    import shell
    monkeypatch.setattr(shell, "is_public", lambda: on)


def _flow_row(public):
    return _row("flow", "tailwind", {"call_lean": 12.0, "put_lean": 1.0, "calls": 10,
                                     "puts": 4, "contracts": 14},
                {"verdict": "neutral", "facts": {"call_lean": 2.0}},
                estimate=True, public=public)


def _with_flow(public):
    view = _view()
    view["rows"][4] = _flow_row(public)
    view["tally"] = {"tailwind": 3, "headwind": 2, "neutral": 0, "none": 1}
    return view


@pytest.mark.parametrize("flag", [False, "true", None])
def test_the_public_origin_never_shows_a_flow_row_not_marked_public(monkeypatch, flag):
    """Flow Alerts has its own switch for the bought/sold estimate ([sides]
    public). A reading built from the estimate must not put it back on the
    public screens: no figures, no chip, no "was", and not in the tally."""
    _public(monkeypatch)
    shown = d.read_view_shown(_with_flow(flag))
    row = {r["key"]: r for r in d.read_rows(shown)}["flow"]
    assert row["verdict_word"] == "No reading"
    assert row["chip_class"] == d.READ_CHIPS["none"]
    assert row["reading"] == d.READ_NOT_SHOWN and row["since"] == ""
    assert "12" not in row["reading"] and "Neutral" not in row["since"]
    # The count the head prints is of the rows as DRAWN.
    assert d.read_header(shown, _at(12, 50))["tally"] == (
        "2 tailwinds · 2 headwinds · 2 no reading")
    # The other five rows are untouched.
    assert [r["verdict_word"] for r in d.read_rows(shown)] == [
        "Tailwind", "Tailwind", "Headwind", "Headwind", "No reading", "No reading"]


def test_the_public_origin_shows_a_flow_row_marked_public(monkeypatch):
    _public(monkeypatch)
    view = _with_flow(True)
    shown = d.read_view_shown(view)
    assert shown is view
    row = {r["key"]: r for r in d.read_rows(shown)}["flow"]
    assert row["verdict_word"] == "Tailwind" and row["since"] == "was Neutral"


def test_the_app_shows_the_flow_row_whatever_its_public_flag(monkeypatch):
    _public(monkeypatch, on=False)
    view = _with_flow(False)
    assert d.read_view_shown(view) is view
    assert {r["key"]: r for r in d.read_rows(view)}["flow"]["verdict_word"] == "Tailwind"


def test_redacting_a_row_does_not_change_the_shared_view(monkeypatch):
    """``read_shared`` hands every tab the SAME parsed object."""
    _public(monkeypatch)
    view = _with_flow(False)
    d.read_view_shown(view)
    assert view["rows"][4]["verdict"] == "tailwind" and view["tally"]["tailwind"] == 3


# --- hidden ------------------------------------------------------------------------

def test_a_switched_off_market_read_hides_the_panel_everywhere(monkeypatch):
    off = {"enabled": False, "date": MON, "ts": _ts(12, 47), "public": False,
           "slot": "", "rows": [], "tally": {}, "history": []}
    for public in (False, True):
        _public(monkeypatch, on=public)
        assert d.read_hidden(off) is True


def test_a_reading_not_marked_public_hides_the_panel_on_the_public_origin(monkeypatch):
    _public(monkeypatch)
    assert d.read_hidden(_view(public=False)) is True
    assert d.read_hidden(_view(public="true")) is True
    assert d.read_hidden(_view(public=True)) is False
    _public(monkeypatch, on=False)
    assert d.read_hidden(_view(public=False)) is False


@pytest.mark.parametrize("view", [None, 5])
@pytest.mark.parametrize("public", [False, True])
def test_nothing_published_yet_is_not_hidden(monkeypatch, view, public):
    """It is the "no market read yet" state, which the panel says in words."""
    _public(monkeypatch, on=public)
    assert d.read_hidden(view) is False


# --- drawn --------------------------------------------------------------------------

def _draw(monkeypatch, view):
    """Render the whole Desk with ``view`` on the bus. Returns ``(visible,
    status, texts)``: whether the Market read button is on the page, the line
    beside it, and every text in its dialog."""
    import test_desk as td
    data = td._full_payloads()
    if view is not None:
        data[d.READ_VIEW] = view
    td._seed_bus(monkeypatch, data)
    made, real = [], d.build_popups
    monkeypatch.setattr(d, "build_popups", lambda actions: made.append(real(actions)) or made[0])
    d.render()
    (popup,) = made
    inside = [getattr(e, "text", None) for holder in (popup.read_head, popup.read_body)
              for e in holder.descendants()]
    return popup.read_group.visible, popup.read_status.text, [t for t in inside if t]


def _now_view(**over):
    now = datetime.datetime.now(CT)
    return _view(date=now.date().isoformat(), ts=int(now.timestamp()), **over)


def test_the_dialog_draws_a_seeded_reading(monkeypatch):
    visible, status, texts = _draw(monkeypatch, _now_view())
    assert visible is True
    assert "$SPX +0.69% · $NDX +0.79%" in texts
    assert [t for t in texts if t in ("TAILWIND", "HEADWIND", "NEUTRAL", "NO READING")] \
        == ["TAILWIND", "TAILWIND", "HEADWIND", "HEADWIND", "NEUTRAL", "NO READING"]
    assert list(d.READ_HEADS) == [t for t in texts if t in d.READ_HEADS]
    assert "2 tailwinds · 2 headwinds · 1 neutral · 1 no reading" in texts


def test_the_status_beside_the_button_is_the_time_alone(monkeypatch):
    """With the dialog closed the page still says when the reading was taken.
    The count is in the dialog, not on the button (by request, 2026-11-30)."""
    _visible, status, texts = _draw(monkeypatch, _now_view())
    assert status == "12:45 CT · next 13:00"
    assert "2 tailwinds · 2 headwinds · 1 neutral · 1 no reading" in texts


def test_read_status_leaves_out_what_is_blank():
    assert d.read_status({"text": "12:45 CT", "tally": ""}) == "12:45 CT"
    assert d.read_status({"text": "12:45 CT", "tally": "2 tailwinds"}) == "12:45 CT"
    assert d.read_status({"text": "", "tally": ""}) == ""


def test_with_no_reading_the_button_stays_and_the_dialog_says_so(monkeypatch):
    visible, status, texts = _draw(monkeypatch, None)
    assert visible is True and status == ""
    assert d.READ_WAITING in texts


def test_the_public_desk_has_no_button_for_a_reading_marked_not_public(monkeypatch):
    _public(monkeypatch)
    visible, status, texts = _draw(monkeypatch, _now_view(public=False))
    assert visible is False and status == ""
    # Not "No market read yet": that would be a false statement about a
    # reading the operator has chosen not to show.
    assert texts == []


def test_a_switched_off_market_read_has_no_button(monkeypatch):
    off = {"enabled": False, "date": MON, "ts": _ts(12, 47), "public": False,
           "slot": "", "rows": [], "tally": {}, "history": []}
    visible, status, texts = _draw(monkeypatch, off)
    assert visible is False and status == "" and texts == []


def test_the_public_dialog_draws_the_flow_row_as_not_shown(monkeypatch):
    _public(monkeypatch)
    view = _with_flow(False)
    now = datetime.datetime.now(CT)
    view.update(date=now.date().isoformat(), ts=int(now.timestamp()))
    visible, status, texts = _draw(monkeypatch, view)
    assert visible is True and d.READ_NOT_SHOWN in texts
    assert not any("points bought over sold" in t for t in texts)
    # The count in the dialog is of the rows as drawn.
    assert "2 tailwinds · 2 headwinds · 2 no reading" in texts
    assert "tailwind" not in status


def test_a_stale_reading_keeps_the_buttons_line_in_the_common_colour(monkeypatch):
    """The three header buttons' second lines read in one colour (the operator,
    2026-12-05): a reading from an earlier day says so in its words ("Fri 2
    Oct"), and the dialog's rows still grey."""
    import test_desk as td
    td._seed_bus(monkeypatch, {**td._full_payloads(), d.READ_VIEW: _view(
        date="2026-10-02", slot="15:00", ts=_ts(15, 0, "2026-10-02"),
        next_slot=None, final=True)})
    made, real = [], d.build_popups
    monkeypatch.setattr(d, "build_popups", lambda actions: made.append(real(actions)) or made[0])
    d.render()
    assert "opacity-50" not in made[0].read_status._classes
    assert made[0].read_status._classes == made[0].idea_status._classes
    assert made[0].read_status.text == "Fri Oct 2 · 15:00 CT"


def test_a_reading_withdrawn_while_the_dialog_is_open_closes_it(monkeypatch):
    import test_desk as td
    td._seed_bus(monkeypatch, {**td._full_payloads(), d.READ_VIEW: _now_view()})
    made, real = [], d.build_popups
    monkeypatch.setattr(d, "build_popups", lambda actions: made.append(real(actions)) or made[0])
    d.render()
    popup = made[0]
    popup.read_dialog.open()
    assert popup.read_dialog.dialog.value is True
    off = {"enabled": False, "date": MON, "ts": _ts(12, 47), "public": False, "rows": []}
    d.paint_read(popup, off, {})
    assert popup.read_dialog.dialog.value is False
    assert popup.read_group.visible is False


# --- wiring ------------------------------------------------------------------------

def test_the_view_is_polled_and_has_its_own_region():
    assert d.READ_VIEW == "market:read"
    assert d.READ_VIEW in d.VIEWS
    assert d._REGION_VIEWS["read"] == (d.READ_VIEW,)


def test_the_two_panels_are_gone_and_the_header_holds_their_buttons():
    """2026-10-06, by request: the Market read card and the MARKET SUMMARY
    frame left the page for two dialogs opened from the header."""
    src = inspect.getsource(d.render)
    # The header is held in ``head`` since 2026-11-30, because the freshness
    # dot is drawn into its actions row before the two buttons.
    assert "head = kit.header(" in src
    assert "build_popups(head.actions)" in src
    assert 'ui.label("MARKET SUMMARY")' not in src
    assert 'PANEL_HEADS["read"]' not in src and "read" not in d.PANEL_HEADS
    assert "_paint_summary" not in src


def test_the_painter_is_module_level_and_wired_without_a_new_nested_function():
    assert callable(d.paint_read)
    src = inspect.getsource(d.render)
    assert '"read": lambda: paint_read(' in src
    # ...and the one-second clock re-checks it, so a reading that stops
    # updating greys without waiting for a new one to arrive.
    tick = src[src.index("def _tick_clock("):src.index("async def _poll(")]
    assert "tick_popups(" in tick
    clock = inspect.getsource(d.tick_popups)
    assert "paint_read(" in clock and "force=False" in clock


def test_the_dialog_says_what_it_is_and_what_it_is_not():
    title, use_line = d.READ_TITLE, d.READ_USE_LINE
    assert title == "Market read"
    assert "for stocks" in use_line and "not a forecast" in use_line


# --- the Volume row -----------------------------------------------------------

_VOLUME_FACTS = {
    "symbols": [{"symbol": "SPY", "pace": 1.4, "up_share": 0.61, "word": "heavy"},
                {"symbol": "QQQ", "pace": 1.25, "up_share": None, "word": "heavy"}],
    "sector_up_share": 0.58, "through": "12:10", "pace": 1.4, "range_hint": "wider"}


def test_the_volume_row_reads_each_symbol_against_usual_and_says_what_followed():
    assert d.read_reading("volume", _VOLUME_FACTS, "tailwind") == (
        "SPY 1.40 times usual, 61.00% in rising bars · QQQ 1.25 times usual · "
        "58.00% of sector dollars in rising sectors · "
        "wider moves have followed heavy volume, either way")


def test_the_volume_row_never_prints_a_missing_figure_as_zero():
    facts = {"symbols": [{"symbol": "SPY", "pace": None, "up_share": None}],
             "sector_up_share": None, "range_hint": None}
    got = d.read_reading("volume", facts, "none")
    assert got == f"SPY {d._DASH}" and "0.00" not in got
    assert d.read_reading("volume", {"symbols": []}, "none") == d._DASH
    assert d.read_reading("volume", None, "none") == d._DASH


def test_an_unknown_range_code_adds_nothing():
    got = d.read_reading("volume", {**_VOLUME_FACTS, "range_hint": "sideways"}, "neutral")
    assert "either way" not in got and "sideways" not in got


def test_the_volume_rows_since_compares_its_pace():
    now = {"verdict": "neutral", "facts": {"pace": 1.4}, "prev": {"verdict": "neutral",
                                                                  "facts": {"pace": 1.25}}}
    assert d.read_since("volume", now) == "+0.15 times usual"
    same = {**now, "prev": {"verdict": "neutral", "facts": {"pace": None}}}
    assert d.read_since("volume", same) == "unchanged"


def test_the_volume_row_has_a_question_and_a_use_line_that_counts_it():
    rows = d.read_rows({"rows": [{"key": "volume", "verdict": "neutral", "facts": _VOLUME_FACTS}]})
    assert rows[0]["question"] == "Volume" and rows[0]["verdict_word"] == "Neutral"
    assert d.READ_USE_LINE.startswith("Seven readings")


# --- the dispersion index on the Volatility row (2026-11-14) -------------------
_VOL_FACTS = {"vix_level": 15.55, "vix_pct": 1.57, "vix1d": 8.49, "vix3m": 18.04}


def test_volatility_reading_shows_the_dispersion_index_when_it_has_one():
    assert d.read_reading("volatility", {**_VOL_FACTS, "dspx": 38.42, "dspx_pct": -0.5},
                             "headwind") == (
        "VIX 15.55 (+1.57%) · one-day 8.49 · three-month 18.04"
        " · dispersion (DSPX) 38.42 (-0.50%)")


def test_volatility_reading_leaves_a_missing_dispersion_index_out():
    assert d.read_reading("volatility", {**_VOL_FACTS, "dspx": None, "dspx_pct": None},
                             "headwind") == (
        "VIX 15.55 (+1.57%) · one-day 8.49 · three-month 18.04")


def test_volatility_reading_shows_a_level_with_no_change():
    assert d.read_reading("volatility", {**_VOL_FACTS, "dspx": 38.42}, "headwind").endswith(
        " · dispersion (DSPX) 38.42")
