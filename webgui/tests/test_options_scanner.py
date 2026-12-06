"""Tests for the scanner quality-score coloring (pages/options/scanner.py).

``score_zone_color`` maps a composite score (0-100) to a hex zone color,
matching the speedometer zones in pages/options/svg.py. ``signal_rows`` stamps
each row with ``_score_color`` so the table body-cell slot can render a colored
chip.
"""
from pages.options.theme import NEG_HEX, POS_HEX, WARN_HEX  # noqa: F401
import bus_client
import pytest

from pages.options import scanner


@pytest.fixture
def fresh_bus():
    """Fresh fakeredis-backed Bus per test so cache state does not leak (the
    ``bus_client.reset()`` idiom from test_bus_client.py)."""
    bus_client.reset()
    yield
    bus_client.reset()


def test_score_zone_color_none():
    assert scanner.score_zone_color(None) == "#666666"


def test_score_zone_color_red():
    assert scanner.score_zone_color(30) == scanner.RED


def test_score_zone_color_amber():
    assert scanner.score_zone_color(50) == scanner.AMBER


def test_score_zone_color_blue():
    assert scanner.score_zone_color(60) == scanner.BLUE


def test_score_zone_color_green():
    assert scanner.score_zone_color(90) == scanner.GREEN


def test_score_zone_color_boundaries():
    # Zone edges are exclusive lower bounds: <40 RED, <55 AMBER, <75 BLUE, else GREEN.
    assert scanner.score_zone_color(39) == scanner.RED
    assert scanner.score_zone_color(40) == scanner.AMBER
    assert scanner.score_zone_color(54) == scanner.AMBER
    assert scanner.score_zone_color(55) == scanner.BLUE
    assert scanner.score_zone_color(74) == scanner.BLUE
    assert scanner.score_zone_color(75) == scanner.GREEN


def test_signal_columns_merges_short_long_into_strikes():
    """Short + Long collapse into one compact 'Strikes' column so the right-hand
    columns (Score/Grade/actions) fit without horizontal scrolling."""
    fields = [c["field"] for c in scanner.signal_columns()]
    assert "strikes" in fields
    assert "short_strike" not in fields and "long_strike" not in fields


def test_signal_rows_builds_strikes_for_spread():
    rows = scanner.signal_rows([
        {"symbol": "SPY", "type": "PCS", "short_strike": 450, "long_strike": 445}])
    assert rows[0]["strikes"] == "450.00/445.00"


def test_signal_rows_builds_strikes_for_iron_condor():
    rows = scanner.signal_rows([
        {"symbol": "SPY", "type": "IC", "short_strike": 450, "long_strike": 445,
         "call_short": 460, "call_long": 465}])
    assert rows[0]["strikes"] == "P450.00/445.00 C460.00/465.00"


def test_signal_rows_show_the_full_expiration():
    rows = scanner.signal_rows([{"symbol": "SPY", "expiration": "2026-06-26"}])
    assert rows[0]["expiration"] == "2026-06-26"


def test_signal_rows_strikes_print_two_places():
    """A whole-number strike keeps its decimals: 1085.00, never 1085 or 1085.0."""
    rows = scanner.signal_rows([
        {"symbol": "MU", "type": "PCS", "short_strike": 1085.0, "long_strike": 1070.0}])
    assert rows[0]["strikes"] == "1085.00/1070.00"


def test_signal_columns_include_iv_rank():
    """0-DTE / Swing tables carry a Vol Rank column (dealer-cheap/rich context).

    ⚠ The label is "Vol Rank" and the FIELD stays ``iv_rank``. The number ranks
    current ATM IV inside the 52-week REALIZED-vol distribution, which the engine
    module has said since 2026-04-19; the screens said "IV Rank" until 2026-09-12.
    Renaming the field too would be a contract change for no gain.
    """
    cols = {c["field"]: c["label"] for c in scanner.signal_columns()}
    assert cols.get("iv_rank") == "Vol Rank"


def test_signal_rows_carry_iv_rank_rounded():
    """The per-symbol Vol Rank injected by the engine shows as a whole number, and a
    missing/non-numeric rank is blank (None), not a fabricated 0."""
    rows = scanner.signal_rows([
        {"symbol": "SPY", "type": "PCS", "iv_rank": 47.6},
        {"symbol": "QQQ", "type": "PCS"},                       # no iv_rank key
    ])
    by_sym = {r["symbol"]: r for r in rows}
    assert by_sym["SPY"]["iv_rank"] == 48
    assert by_sym["QQQ"]["iv_rank"] is None


def test_iv_rank_value_helper():
    assert scanner.iv_rank_value(72.4) == 72
    assert scanner.iv_rank_value(0) == 0
    assert scanner.iv_rank_value(None) is None
    assert scanner.iv_rank_value("x") is None


def test_score_zone_class_maps_zones():
    assert scanner.score_zone_class(80) == f"bg-[{POS_HEX}]"
    assert scanner.score_zone_class(60) == "bg-[#42a5f5]"
    assert scanner.score_zone_class(50) == f"bg-[{WARN_HEX}]"
    assert scanner.score_zone_class(30) == f"bg-[{NEG_HEX}]"
    assert scanner.score_zone_class(None) == "bg-[#666666]"


def test_signal_rows_stamp_score_class():
    rows = scanner.signal_rows([
        {"symbol": "HI", "composite_score": 90},
        {"symbol": "LO", "composite_score": 30},
        {"symbol": "NA"},
    ])
    by_sym = {r["symbol"]: r for r in rows}
    assert by_sym["HI"]["_score_class"] == f"bg-[{POS_HEX}]"
    assert by_sym["LO"]["_score_class"] == f"bg-[{NEG_HEX}]"
    assert by_sym["NA"]["_score_class"] == "bg-[#666666]"


def _sig(symbol, **kw):
    base = {"symbol": symbol, "type": "PCS", "short_strike": 100,
            "long_strike": 95, "expiration": "2026-06-19"}
    base.update(kw)
    return base


# ── signal identity (_sig_key) ───────────────────────────────────────────────
def test_sig_key_uses_the_engine_id():
    assert scanner._sig_key({"id": "SPY_PCS_2026-07-17_450_445"}) == \
        "SPY_PCS_2026-07-17_450_445"


def test_sig_key_distinguishes_display_rows_at_different_strikes():
    """REGRESSION: ``_sig_key`` is fed DISPLAY rows by the page, and ``signal_rows``
    merges short+long into ONE ``strikes`` cell — so a strike-rebuilt key collapsed
    every row on a symbol/type/expiry onto 'SPY|PCS|None|None|07/17' and a genuinely
    new signal at different strikes went unmarked. Keying off the engine's unique
    ``id`` keeps them distinct."""
    rows = scanner.signal_rows([
        {"id": "SPY_PCS_2026-07-17_450_445", "symbol": "SPY", "type": "PCS",
         "short_strike": 450, "long_strike": 445, "expiration": "2026-07-17"},
        {"id": "SPY_PCS_2026-07-17_460_455", "symbol": "SPY", "type": "PCS",
         "short_strike": 460, "long_strike": 455, "expiration": "2026-07-17"},
    ])
    assert len({scanner._sig_key(r) for r in rows}) == 2


def test_sig_key_falls_back_to_the_composite_key_without_an_id():
    """alerts.py feeds RAW signals; an id-less signal must still key on its legs
    rather than collapsing every id-less signal onto one key."""
    a = scanner._sig_key(_sig("SPY", short_strike=100, long_strike=95))
    b = scanner._sig_key(_sig("SPY", short_strike=110, long_strike=105))
    assert a != b


# ── NEW markers: unseen-since-you-last-VIEWED-the-page (date-scoped, id-keyed) ─
DAY, NEXT_DAY = "2026-07-16", "2026-07-17"


def test_unseen_ids_marks_everything_on_a_cold_state():
    scanner._reset_seen_state()
    assert scanner.unseen_ids({"a", "b"}, DAY) == {"a", "b"}


def test_unseen_ids_does_not_mark_them_seen():
    """``unseen_ids`` is a pure QUERY — calling it twice must not clear the marks
    (only ``acknowledge_ids`` does)."""
    scanner._reset_seen_state()
    scanner.unseen_ids({"a"}, DAY)
    assert scanner.unseen_ids({"a"}, DAY) == {"a"}


def test_acknowledge_ids_clears_them():
    scanner._reset_seen_state()
    scanner.acknowledge_ids({"a", "b"}, DAY)
    assert scanner.unseen_ids({"a", "b"}, DAY) == set()


def test_only_ids_unseen_since_the_last_view_are_new():
    scanner._reset_seen_state()
    scanner.acknowledge_ids({"a", "b"}, DAY)
    assert scanner.unseen_ids({"a", "b", "c"}, DAY) == {"c"}


def test_marks_accumulate_across_scans_until_the_page_is_viewed():
    """The point of the rework: the OLD marker cleared on the next scan whether or
    not anyone looked. Repeated scans while away must ACCUMULATE unseen ids."""
    scanner._reset_seen_state()
    scanner.acknowledge_ids({"a"}, DAY)          # viewed the page
    scanner.unseen_ids({"a", "b"}, DAY)          # scan lands while away
    assert scanner.unseen_ids({"a", "b", "c"}, DAY) == {"b", "c"}   # b still new


def test_seen_state_resets_on_a_new_day():
    scanner._reset_seen_state()
    scanner.acknowledge_ids({"a"}, DAY)
    assert scanner.unseen_ids({"a"}, NEXT_DAY) == {"a"}


def test_acknowledge_on_a_new_day_drops_yesterdays_ids():
    scanner._reset_seen_state()
    scanner.acknowledge_ids({"a"}, DAY)
    scanner.acknowledge_ids({"b"}, NEXT_DAY)
    assert scanner.unseen_ids({"a"}, NEXT_DAY) == {"a"}


def test_new_ids_for_paint_snapshots_before_acknowledging():
    """ORDERING IS LOAD-BEARING — the paint must snapshot ``unseen`` BEFORE it
    acknowledges. Acknowledge first and nothing is ever New."""
    scanner._reset_seen_state()
    assert scanner.new_ids_for_paint({"a"}, DAY, acknowledge=True) == {"a"}
    assert scanner.new_ids_for_paint({"a"}, DAY, acknowledge=True) == set()


def test_new_ids_for_paint_without_acknowledge_keeps_the_marks():
    """A background version-poll repaint is NOT a view — it must not clear marks."""
    scanner._reset_seen_state()
    assert scanner.new_ids_for_paint({"a"}, DAY, acknowledge=False) == {"a"}
    assert scanner.new_ids_for_paint({"a"}, DAY, acknowledge=False) == {"a"}


def test_stamp_new_sets_flag_from_keys():
    rows = [_sig("AAA"), _sig("BBB")]
    new_keys = {scanner._sig_key(_sig("BBB"))}
    scanner.stamp_new(rows, new_keys)
    by_sym = {r["symbol"]: r for r in rows}
    assert by_sym["AAA"]["_new"] is False
    assert by_sym["BBB"]["_new"] is True


def test_stamp_new_matches_rows_by_id():
    rows = scanner.signal_rows([
        {"id": "keep", "symbol": "AAA"}, {"id": "fresh", "symbol": "BBB"}])
    scanner.stamp_new(rows, {"fresh"})
    by_sym = {r["symbol"]: r for r in rows}
    assert by_sym["BBB"]["_new"] is True and by_sym["AAA"]["_new"] is False


# ── day union: the envelope's date is a GATE, not decoration ─────────────────
def _day_env(date, **lists):
    env = {"date": date}
    env.update(lists)
    return env


def test_day_is_today_true_for_todays_envelope():
    assert scanner.day_is_today(_day_env(DAY), today=DAY) is True


def test_day_is_today_false_for_yesterdays_envelope():
    assert scanner.day_is_today(_day_env("2026-07-15"), today=DAY) is False


def test_day_is_today_false_for_an_empty_or_dateless_envelope():
    assert scanner.day_is_today({}, today=DAY) is False
    assert scanner.day_is_today({"signals_0dte": [{"id": "a"}]}, today=DAY) is False


def test_day_signals_returns_todays_list():
    env = _day_env(DAY, signals_0dte=[{"id": "a", "live": True}])
    assert scanner.day_signals(env, "signals_0dte", today=DAY) == [{"id": "a", "live": True}]


def test_yesterdays_envelope_renders_no_rows_even_though_its_signals_say_live():
    """The merge is best-effort and leaves the key UNTOUCHED on failure, so the
    failure mode is STALE, not absent: on a failed first scan of a new day the key
    still holds yesterday's envelope INCLUDING live=True entries. Rendering it blind
    presents day-old signals as live and tradeable."""
    stale_env = _day_env("2026-07-15", signals_0dte=[
        {"id": "a", "symbol": "SPY", "live": True, "stale_since": None}])
    sigs = scanner.day_signals(stale_env, "signals_0dte", today=DAY)
    assert sigs == []
    assert scanner.signal_rows(sigs) == []


def test_day_signals_tolerates_a_missing_or_malformed_list():
    env = _day_env(DAY, signals_0dte="not-a-list")
    assert scanner.day_signals(env, "signals_0dte", today=DAY) == []
    assert scanner.day_signals(env, "signals_directional", today=DAY) == []


def test_today_ct_is_an_iso_date_in_central_time():
    import datetime as dt
    from zoneinfo import ZoneInfo
    assert scanner.today_ct() == dt.datetime.now(ZoneInfo("America/Chicago")).date().isoformat()


# ── day-cap truncation notice (no silent caps) ───────────────────────────────
def test_day_note_surfaces_truncation():
    env = _day_env(DAY, truncated={"signals_0dte": 12, "signals_swing": 3})
    note = scanner.day_note(env, today=DAY)
    assert "15" in note and "dropped" in note.lower()


def test_day_note_is_empty_when_nothing_was_truncated():
    assert scanner.day_note(_day_env(DAY, signals_0dte=[]), today=DAY) == ""


def test_day_note_singular_for_one_dropped_signal():
    note = scanner.day_note(_day_env(DAY, truncated={"signals_swing": 1}), today=DAY)
    assert "1 earlier signal " in note


def test_day_note_flags_a_stale_dated_envelope():
    note = scanner.day_note(_day_env("2026-07-15", signals_0dte=[{"id": "a"}]), today=DAY)
    assert "previous session" in note


def test_day_note_empty_when_the_service_is_cold():
    # status_line already reports a cold service - don't say it twice.
    assert scanner.day_note({}, today=DAY) == ""


def test_truncated_note_absent_safe():
    assert scanner.truncated_note({}) == ""
    assert scanner.truncated_note({"truncated": {}}) == ""
    assert scanner.truncated_note(None) == ""


# ── dropped-out (stale) signals stay visible, dimmed + frozen ────────────────
def test_stamp_stale_dims_a_dropped_signal():
    sigs = [{"id": "a", "symbol": "SPY", "live": False,
             "stale_since": "2026-07-16T13:32:00"}]
    rows = scanner.stamp_stale(scanner.signal_rows(sigs), sigs)
    assert rows[0]["_stale"] is True
    assert rows[0]["_row_class"] == scanner.STALE_ROW_CLASS
    assert rows[0]["stale_since"] == "1:32 PM"


def test_stamp_stale_leaves_a_live_signal_undimmed():
    sigs = [{"id": "a", "symbol": "SPY", "live": True, "stale_since": None}]
    rows = scanner.stamp_stale(scanner.signal_rows(sigs), sigs)
    assert rows[0]["_stale"] is False
    assert rows[0]["_row_class"] == ""
    assert rows[0]["stale_since"] == ""


def test_stamp_stale_treats_an_absent_live_key_as_live():
    """A payload from the OLD live-only cache:options:scan carries no ``live`` key
    at all — it must NOT read as stale. Hence ``live is False``, not ``not live``."""
    sigs = [{"id": "a", "symbol": "SPY"}]
    rows = scanner.stamp_stale(scanner.signal_rows(sigs), sigs)
    assert rows[0]["_stale"] is False
    assert rows[0]["_row_class"] == ""


def test_stamp_stale_joins_by_id_not_by_position():
    """``signal_rows`` re-sorts by score, so the row order does not match the signal
    order — the stale join must key on id."""
    sigs = [{"id": "lo", "symbol": "LO", "composite_score": 10, "live": False,
             "stale_since": "2026-07-16T13:32:00"},
            {"id": "hi", "symbol": "HI", "composite_score": 90, "live": True}]
    rows = scanner.stamp_stale(scanner.signal_rows(sigs), sigs)
    by_sym = {r["symbol"]: r for r in rows}
    assert rows[0]["symbol"] == "HI"          # re-sorted: order differs from sigs
    assert by_sym["LO"]["_stale"] is True
    assert by_sym["HI"]["_stale"] is False


def test_signal_columns_carry_a_dropped_column():
    """That the column EXISTS at all — its label is pinned by
    ``test_the_dropped_column_says_it_holds_a_TIME`` below. Without this column
    a dropped signal is indistinguishable from a live one, which is the whole
    point of reading the day union rather than the live scan."""
    cols = {c["field"]: c["label"] for c in scanner.signal_columns()}
    assert "stale_since" in cols and cols["stale_since"]


def test_the_row_class_fn_still_binds_the_stamped_field():
    """The dimming is a table prop no row test can reach, so a rename of
    ``_row_class`` would silently kill it while every row test stayed green.

    The page's own ``_ROW_CLASS_PROP`` went with the 2026-09-19 page-kit
    migration: ``kit.ROW_CLASS_FN`` composes this page's stale dimming with the
    kit's selected-row accent, so the binding is pinned there now. Both halves,
    because a fn that dropped ``_row_class`` for ``_selected`` would pass a
    check for either one alone."""
    from pages import ui_kit as kit
    assert "_row_class" in kit.ROW_CLASS_FN
    assert "_selected" in kit.ROW_CLASS_FN


# ── a dropped signal is frozen at an hours-old price: never paper-tradeable ──
def test_stamp_stale_blocks_paper_on_a_dropped_row():
    """``paper_create`` records ``signal['credit']`` VERBATIM with no re-pricing,
    so booking a dropped row writes a fictional entry (a 9:30 credit stamped with a
    2pm entry_time) into the manual book — which IS the scanner-baseline-vs-decider
    benchmark. Before the day union this path did not exist; persistence created it."""
    sigs = [{"id": "a", "symbol": "SPY", "type": "PCS", "live": False,
             "stale_since": "2026-07-16T11:00:00"}]
    rows = scanner.stamp_stale(scanner.signal_rows(sigs), sigs)
    assert rows[0]["_allow_paper"] is False


def test_stamp_stale_leaves_paper_available_on_a_live_row():
    """A gate that blocks everything is as broken as one that blocks nothing."""
    sigs = [{"id": "a", "symbol": "SPY", "type": "PCS", "live": True}]
    rows = scanner.stamp_stale(scanner.signal_rows(sigs), sigs)
    assert rows[0]["_allow_paper"] is True


def test_stamp_stale_leaves_paper_available_when_live_is_absent():
    sigs = [{"id": "a", "symbol": "SPY", "type": "PCS"}]
    rows = scanner.stamp_stale(scanner.signal_rows(sigs), sigs)
    assert rows[0]["_allow_paper"] is True


def test_stamp_stale_only_ever_narrows_the_paper_gate():
    """A LIVE naked short is already un-tradeable (undefined risk) — the stale pass
    must not hand it a Paper button back."""
    naked = {"id": "n", "symbol": "SPY", "type": "SHORT_CALL", "live": True,
             "unbounded_loss": True, "max_profit": 1.2, "legs": [],
             "strategy_label": "Short Call", "bias": "bearish"}
    rows = scanner.stamp_stale(scanner.directional_rows([naked]), [naked])
    assert rows[0]["_allow_paper"] is False


def test_stamp_stale_blocks_paper_on_a_stale_directional_long():
    sigs = [dict(_DIR_SIG, live=False, stale_since="2026-07-16T11:00:00")]
    rows = scanner.stamp_stale(scanner.directional_rows(sigs), sigs)
    assert rows[0]["_allow_paper"] is False


# ── bounded DOM: the day union reaches ~1,746 rows per list ──────────────────
def test_table_pagination_is_bounded():
    """Quasar reads ``rowsPerPage: 0`` as INFINITE. Unpaginated, the day's three
    tables would render ~5,238 rows x 13-16 columns (~75k cells, many carrying a
    q-badge/q-tooltip) and rebuild them wholesale on every scan — worst at 3pm,
    exactly when a trader is looking."""
    assert scanner._TABLE_PAGINATION["rowsPerPage"] > 0


# ── the ~4.5 MB day payload never blocks the event loop ─────────────────────
def test_read_all_returns_both_views(fresh_bus):
    bus = bus_client.bus()
    bus.cache_set("cache:options:scan_day", {"date": DAY, "signals_0dte": []})
    bus.cache_set("cache:options:scan", {"timestamp": "x", "signals_0dte": []})
    day_env, live = scanner._read_all()
    assert day_env["date"] == DAY and live["timestamp"] == "x"


def test_read_all_is_graceful_when_the_service_is_cold(fresh_bus):
    assert scanner._read_all() == ({}, {})


def test_render_reads_the_day_payload_off_the_event_loop():
    """The day union serializes to ~4.5 MB by day's end (~880 B x ~5,238 entries),
    and building its ~5,238 display rows is likewise heavy. Both read+build sites —
    the first paint and the on-change repaint — must go through ``run.io_bound``
    (via _read_and_build, which reads AND builds the rows off the loop); the 2 s
    poll itself stays on-loop (it reads only ``:ver`` ints)."""
    import inspect
    src = inspect.getsource(scanner.render)
    assert src.count("run.io_bound(_read_and_build)") == 2
    # No un-wrapped payload read may remain in render (read_versions is the cheap
    # :ver probe and is deliberately allowed to stay on the loop).
    assert "bus_client.read(" not in src


def test_read_and_build_builds_rows_off_loop(fresh_bus):
    """_read_and_build reads BOTH payloads and constructs the display rows in one
    off-thread call, so only the UI assignment is left for the event loop."""
    bus = bus_client.bus()
    bus.cache_set("cache:options:scan_day",
                  {"date": scanner.today_ct(), "signals_0dte": [], "signals_swing": [],
                   "signals_directional": []})
    bus.cache_set("cache:options:scan", {"timestamp": "x", "signals_0dte": []})
    built = scanner._read_and_build()
    assert set(built["rows"]) == {"signals_0dte", "signals_swing", "signals_directional",
                                  "structures_0dte", "structures_swing"}
    assert built["live"]["timestamp"] == "x"
    assert isinstance(built["by_id"], dict)


# ── Directional tab (single-leg long/short calls+puts, Fit+Quality scored) ───
_DIR_SIG = {"id": "SPY_LONG_CALL_2026-07-17_450", "symbol": "SPY",
            "type": "LONG_CALL", "family": "DIRECTIONAL",
            "strategy_label": "Long Call", "bias": "bullish",
            "legs": [{"side": "long", "kind": "call", "strike": 450,
                      "expiration": "2026-07-17"}],
            "expiration": "2026-07-17", "dte": 1, "composite_score": 71,
            "grade": "Good", "max_profit": None, "unbounded_profit": True}


def test_directional_columns_lead_with_symbol():
    """The Scanner's directional scan spans the WHOLE watchlist (unlike the
    single-symbol Swing page that strategy_columns was built for), so the symbol
    is load-bearing here."""
    fields = [c["field"] for c in scanner.directional_columns()]
    assert fields[0] == "symbol"
    assert "stale_since" in fields
    # No trailing ``actions`` column since the 2026-09-19 page-kit migration:
    # the selected row's buttons live in the detail panel's footer, so nothing
    # acts on an unselected row and the icon column's width goes to the data.
    assert "actions" not in fields


def test_directional_columns_reuse_the_shared_strategy_columns():
    """Every DATA column of the shared list, and no restating of it.

    ``actions`` is excluded on both sides: the Strategy Finder still carries its
    per-row icon column, and this tab's went with the 2026-09-19 page-kit
    migration - so the shared list cannot be a subset outright any more."""
    from pages.options import strategy_table
    shared = {c["field"] for c in strategy_table.strategy_columns()} - {"actions"}
    fields = {c["field"] for c in scanner.directional_columns()}
    assert shared <= fields
    assert "actions" not in fields


def test_directional_columns_have_no_premium_composite_columns():
    """A Fit+Quality score must never sit beside premium credit-spread economics —
    that is the whole reason directional gets its own tab."""
    fields = {c["field"] for c in scanner.directional_columns()}
    assert "credit" not in fields and "rr_pct" not in fields


def test_directional_rows_carry_the_symbol():
    rows = scanner.directional_rows([_DIR_SIG])
    assert rows[0]["symbol"] == "SPY"
    assert rows[0]["strategy_label"] == "Long Call"


def test_directional_columns_include_iv_rank():
    fields = [c["field"] for c in scanner.directional_columns()]
    assert "iv_rank" in fields


def test_directional_rows_carry_iv_rank():
    rows = scanner.directional_rows([dict(_DIR_SIG, iv_rank=58.0)])
    assert rows[0]["iv_rank"] == 58


def test_directional_rows_badge_a_naked_short_as_undefined_risk():
    naked = dict(_DIR_SIG, id="SPY_SHORT_CALL_2026-07-17_450", type="SHORT_CALL",
                 strategy_label="Short Call", unbounded_profit=False,
                 unbounded_loss=True, max_profit=1.2, max_loss=9999)
    rows = scanner.directional_rows([naked])
    assert rows[0]["_undefined_risk"] is True
    assert rows[0]["max_loss"] == "∞"


def test_directional_rows_never_allow_paper_trading_a_naked_short():
    naked = dict(_DIR_SIG, id="x", type="SHORT_PUT", unbounded_loss=True,
                 max_profit=1.2)
    assert scanner.directional_rows([naked])[0]["_allow_paper"] is False


def test_directional_rows_allow_paper_trading_a_long_option():
    assert scanner.directional_rows([_DIR_SIG])[0]["_allow_paper"] is True


def test_directional_rows_keep_both_windows_of_the_same_type():
    """A 0-DTE and a swing LONG_CALL are two distinct trades (different ids +
    expirations, disambiguated by the DTE column) — never deduped."""
    swing = dict(_DIR_SIG, id="SPY_LONG_CALL_2026-07-24_450",
                 expiration="2026-07-24", dte=8, composite_score=60)
    rows = scanner.directional_rows([_DIR_SIG, swing])
    assert len(rows) == 2
    assert {r["dte"] for r in rows} == {1, 8}


def test_directional_rows_take_stale_and_new_marks():
    sigs = [dict(_DIR_SIG, live=False, stale_since="2026-07-16T13:32:00")]
    rows = scanner.stamp_stale(scanner.directional_rows(sigs), sigs)
    scanner.stamp_new(rows, {_DIR_SIG["id"]})
    assert rows[0]["_stale"] is True and rows[0]["_new"] is True
    assert rows[0]["stale_since"] == "1:32 PM"


# ── bottom status line ───────────────────────────────────────────────────────
def test_status_line_waiting_when_empty():
    """A cold service must not read as a quiet market. The words are the shared
    ``pages.copy`` constant now — this page had a FOURTH spelling of them, with
    the "the" missing."""
    from pages import copy as shared_copy
    assert scanner.status_line({}) == shared_copy.WAITING_OPTIONS


def test_status_line_has_count_and_cadence_and_leaves_the_clock_to_the_header():
    out = scanner.status_line({
        "signals_0dte": [{}], "signals_swing": [{}, {}],
        "timestamp": "2026-06-15T13:32:00-05:00"})
    assert "Last scan" not in out
    assert "3 live signals" in out
    assert "auto-scans every 15 min" in out


def test_status_line_counts_directional_signals():
    out = scanner.status_line({"signals_0dte": [{}], "signals_swing": [{}],
                              "signals_directional": [{}, {}]})
    assert "4 live signals" in out


def test_status_line_says_LIVE_so_it_cannot_read_as_the_day_count():
    """The tab headers carry the DAY's counts (hundreds by 3pm) while this line
    sums the LAST SCAN (dozens). A bare '37 signals' under tabs reading '(412)'
    reads as a bug — the word 'live' is what makes the ~50x gap legible."""
    out = scanner.status_line({"signals_0dte": [{}], "timestamp": None})
    assert "1 live signal" in out
    assert "1 signals" not in out


def test_status_line_includes_errors():
    out = scanner.status_line({"signals_0dte": [], "signals_swing": [],
                               "errors": ["x"], "timestamp": None})
    assert "1 errors" in out


def test_the_scanner_is_built_from_the_kit():
    import inspect
    src = inspect.getsource(scanner.render)
    assert 'kit.header(screen_names.name("/options/scanner"), view="options:scan", stale=True)' in src
    assert "detail_panel.actions" in src
    assert "add_row_actions" not in src and "add_strategy_row_actions" not in src
    assert "kit.info_dialog(FUNNEL_TITLE)" in src


# ── column labels name the reading, not the field ────────────────────────────
def test_credit_spread_column_labels_say_what_the_cell_holds():
    labels = [c["label"] for c in scanner.signal_columns()]
    # The trailing "" was the ``actions`` column's blank header; it went with
    # the 2026-09-19 page-kit migration (the buttons moved into the panel).
    assert labels == ["Symbol", "Strategy", "Expiry", "DTE", "Strikes",
                      "Credit", "Max loss", "R/R %", "PoP %", "Vol Rank",
                      "Score", "Grade", "Checks", "Seen since", "Score trend",
                      "Dropped at"]


def test_credit_STAYS_because_this_table_holds_no_debits():
    """The opposite call from the Paper Ledger and Captured Signals, where the
    same-named column WAS wrong because those books mix credits and debits.

    ``signal_columns`` is a credit-spread table by construction. The Directional
    tab — the one holding debits — does not use these columns at all:
    ``directional_columns`` is a separate list that deliberately carries no
    credit or R:R economics, because a directional trade is scored by a model
    not commensurable with the premium one.

    Three pages into a pattern, this is the one somebody will 'fix'."""
    labels = {c["name"]: c["label"] for c in scanner.signal_columns()}
    assert labels["credit"] == "Credit"
    directional = {c["label"] for c in scanner.directional_columns()}
    assert "Credit" not in directional


def test_the_dropped_column_says_it_holds_a_TIME():
    """It carries ``stale_since`` — WHEN the signal stopped appearing in a scan,
    not whether it did."""
    labels = {c["name"]: c["label"] for c in scanner.signal_columns()}
    assert labels["stale_since"] == "Dropped at"


def test_dte_stays_bare_here_unlike_captured_signals():
    """Captured Signals had to say "DTE at entry" because its value is frozen at
    capture. This scan reruns every 15 minutes, so a bare DTE is live and
    correct — the two pages differ because the quantities do."""
    labels = {c["name"]: c["label"] for c in scanner.signal_columns()}
    assert labels["dte"] == "DTE"
    from pages.options import captured
    cap = {c["name"]: c["label"] for c in captured.captured_columns()}
    assert cap["dte"] == "DTE at entry"


def test_the_waiting_line_is_the_shared_one():
    """It read "Waiting for options service..." — no "the" — which made it a
    FOURTH spelling of a sentence that already had three."""
    from pages import copy as shared_copy
    assert scanner.status_line(None) == shared_copy.WAITING_OPTIONS
    assert scanner.status_line({}) == shared_copy.WAITING_OPTIONS


def test_the_scanner_help_explains_the_dropped_column():
    """A gap this pass found rather than created: the day union DIMS a dropped
    row and blocks paper-trading it (``stamp_stale``), and nothing told the
    reader why a row had gone grey or why its button had stopped working."""
    import page_help
    text = page_help.HELP_MD["/options/scanner"]
    assert "Dropped at" in text
    low = text.lower()
    assert "paper" in low and ("dimmed" in low or "greyed" in low
                              or "grey" in low)


def test_stamp_persistence_joins_rows_to_setups_through_the_signal():
    rows = [{"id": "MU_PCS_2026-10-17_180_175"}]
    signals = [{"id": "MU_PCS_2026-10-17_180_175",
                "setup_key": "MU|PCS|2026-10-17"}]
    setups = {"MU|PCS|2026-10-17": {"first_seen": "2026-09-17T09:15:00",
                                    "seen": 14, "gaps": 0,
                                    "scores": [60.0, 61.0, 62.0, 66.0]}}
    scanner.stamp_persistence(rows, signals, setups)
    assert rows[0]["seen_since"] == "09:15 · 14x"
    assert rows[0]["score_trend"] == "▲ +6.0"
    assert rows[0]["_trend_state"] == "rising"


def test_stamp_persistence_dashes_a_row_with_no_setup_key():
    rows = [{"id": "X"}]
    scanner.stamp_persistence(rows, [{"id": "X"}], {})
    assert rows[0]["seen_since"] == "—"
    assert rows[0]["score_trend"] == "—"


def test_stamp_persistence_dashes_every_row_when_the_map_is_absent():
    # A pre-change envelope, or a scan whose setups block degraded. Must read as
    # "no reading", never as "brand new".
    rows = [{"id": "X"}]
    scanner.stamp_persistence(rows, [{"id": "X",
                                      "setup_key": "MU|PCS|2026-10-17"}], None)
    assert rows[0]["seen_since"] == "—"
    assert rows[0]["score_trend"] == "—"


def test_stamp_persistence_joins_by_id_not_by_position():
    # The row builders re-sort by score, so row order does not track signal
    # order — the same reason stamp_stale joins rather than zips.
    rows = [{"id": "B"}, {"id": "A"}]
    signals = [{"id": "A", "setup_key": "K_A"}, {"id": "B", "setup_key": "K_B"}]
    setups = {"K_A": {"first_seen": "2026-09-17T09:00:00", "seen": 1,
                      "gaps": 0, "scores": []},
              "K_B": {"first_seen": "2026-09-17T14:00:00", "seen": 9,
                      "gaps": 0, "scores": []}}
    scanner.stamp_persistence(rows, signals, setups)
    assert rows[0]["seen_since"] == "14:00 · 9x"
    assert rows[1]["seen_since"] == "09:00 · 1x"


def test_stamp_persistence_stamps_a_stale_row_too():
    # Reviewing a dropped signal is the POINT of the day union, and its age is
    # frozen, not erased. A stale row keeps its marks.
    rows = [{"id": "X"}]
    signals = [{"id": "X", "setup_key": "K", "live": False,
                "stale_since": "2026-09-17T11:00:00"}]
    setups = {"K": {"first_seen": "2026-09-17T09:15:00", "seen": 8, "gaps": 0,
                    "scores": []}}
    scanner.stamp_persistence(rows, signals, setups)
    assert rows[0]["seen_since"] == "09:15 · 8x"


def test_stamp_persistence_dashes_every_row_when_the_map_is_not_a_mapping():
    # `setups or {}` would cover None, so only a TRUTHY non-dict — a list off a
    # corrupt envelope — exercises the isinstance guard. Without it this raises
    # AttributeError out of the row build, taking the whole page down.
    rows = [{"id": "X"}]
    scanner.stamp_persistence(rows, [{"id": "X", "setup_key": "K"}], ["junk"])
    assert rows[0]["seen_since"] == "—"
    assert rows[0]["score_trend"] == "—"


def test_both_signal_tabs_carry_the_persistence_columns():
    for cols in (scanner.signal_columns(), scanner.directional_columns()):
        names = [c["name"] for c in cols]
        # ADJACENCY, not just ordering. The weaker "seen_since before
        # stale_since" version passes while the Checks column sits wedged
        # between them, which is what the positional insert actually did.
        i = names.index("seen_since")
        assert names[i:i + 3] == ["seen_since", "score_trend", "stale_since"]
        # ``stale_since`` used to be pinned as sitting before ``actions``; that
        # column went with the 2026-09-19 page-kit migration, so the trio now
        # simply ends the table.
        assert "actions" not in names
        assert names[-1] == "stale_since"


def test_the_persistence_column_labels_name_what_the_value_is():
    labels = {c["name"]: c["label"] for c in scanner.signal_columns()}
    assert labels["seen_since"] == "Seen since"
    # NOT "Score" — that column already exists and holds the composite.
    assert labels["score_trend"] == "Score trend"


def test_the_trend_class_maps_a_finite_state_to_a_theme_token():
    from pages.options import theme
    rows = [{"id": "X"}]
    signals = [{"id": "X", "setup_key": "K"}]
    setups = {"K": {"first_seen": "2026-09-17T09:15:00", "seen": 9, "gaps": 0,
                    "scores": [60.0, 61.0, 62.0, 66.0]}}
    scanner.stamp_persistence(rows, signals, setups)
    assert rows[0]["_trend_class"] == theme.TXT_POS


def test_every_trend_state_has_a_class():
    # A state with no entry would render unstyled — silently, and only for the
    # rows in that state.
    assert set(scanner._TREND_CLASSES) == {"rising", "fading", "steady", "new"}


def test_a_dashed_row_still_gets_a_class():
    rows = [{"id": "X"}]
    scanner.stamp_persistence(rows, [{"id": "X"}], {})
    assert rows[0]["_trend_class"]


def test_the_trend_slot_dash_is_the_one_in_the_persistence_module():
    """The slot's ``|| '—'`` net is a SECOND copy of the em-dash, in a Vue string
    no Python test would otherwise reach. It is worth keeping (a row bypassing the
    single stamp site renders a dash, not a blank cell), but only pinned."""
    from pages.options import persistence
    assert persistence.DASH in scanner._TREND_SLOT
    assert "_trend_class" in scanner._TREND_SLOT


def test_build_populate_stamps_the_persistence_columns_from_the_envelope():
    """The wiring: one call site, reading ``setups`` off the day envelope. Without
    it the columns render blank on every row, which looks like an empty map."""
    day_env = {
        "date": scanner.today_ct(),
        "signals_0dte": [{"id": "A", "symbol": "MU", "type": "PCS", "live": True,
                          "setup_key": "K"}],
        "signals_swing": [], "signals_directional": [],
        "setups": {"K": {"first_seen": "2026-09-17T09:15:00", "seen": 12,
                         "gaps": 0, "scores": [60.0, 61.0, 62.0, 66.0]}},
    }
    out = scanner._build_populate(day_env, {})
    row = out["rows"]["signals_0dte"][0]
    assert row["seen_since"] == "09:15 · 12x"
    assert row["score_trend"] == "▲ +6.0"


def test_build_populate_dashes_the_columns_when_the_envelope_has_no_setups():
    """A pre-change envelope. Must read as "no reading", never as "brand new"."""
    day_env = {
        "date": scanner.today_ct(),
        "signals_0dte": [{"id": "A", "symbol": "MU", "type": "PCS", "live": True,
                          "setup_key": "K"}],
        "signals_swing": [], "signals_directional": [],
    }
    row = scanner._build_populate(day_env, {})["rows"]["signals_0dte"][0]
    assert row["seen_since"] == "—" and row["score_trend"] == "—"


def test_the_trend_slot_is_registered_on_every_table():
    """``add_slot`` runs inside ``render()``, which no unit test reaches — so a
    table left off is invisible to every test here and surfaces only as one
    uncoloured tab in the browser. Pinned at SOURCE level, the same reflex as
    ``test_the_row_class_fn_still_binds_the_stamped_field`` uses for the kit's
    ``ROW_CLASS_FN``.

    One registration for three tables since 2026-10-07, when each of the 0-DTE
    and Swing tabs went from two tables to one: every table draws the same row
    shape, so one loop over ``tables`` wires them all. The dict the loop walks
    is pinned too, or a table could drop out of it unnoticed. (It was two
    registrations for five tables: a loop for the two credit tables and one for
    the three tables of normalized rows.)"""
    import inspect
    src = inspect.getsource(scanner)
    assert src.count("add_slot('body-cell-score_trend', _TREND_SLOT)") == 1
    assert "_n.add_slot('body-cell-score_trend', _TREND_SLOT)" in src
    assert "for _n in tables.values():" in src
    assert ('tables = {"0-DTE": table_0dte, "Swing": table_swing, '
            '"Directional": table_dir}') in src


def test_every_table_is_wired_for_paging_and_clicks():
    """Same reflex, for the two things a table left out of a loop silently
    loses: its page requests and its row clicks."""
    import inspect
    src = inspect.getsource(scanner.render)
    assert "for _key, _tbl in tables.items():\n        _wire_paging(_key, _tbl)" in src
    for name in ("table_0dte", "table_swing", "table_dir"):
        assert src.count(name) >= 2, name
    # ONE click handler since the tabs' tables were combined: a table holds
    # both row shapes, and the handler reads which from the signal.
    assert '_n.on("rowClick", _select)' in src
    assert "_x.add_slot('body-cell-strategy_label', _EARNINGS_SLOT)" in src


# ── the tables ship one page, not the day (audit PF-05) ─────────────────────
# Quasar paged CLIENT-side: every repaint, and every 5-minute re-stamp, sent the
# whole day union to the browser (about 4.5 MB by the close) to show 100 rows.

def _day_rows(n):
    return [{"id": f"s{i}", "symbol": f"SYM{i % 80}", "composite_score": float(i % 97),
             "credit": 1.0 + i / 100, "_score_class": "x", "checks": "Clear"}
            for i in range(n)]


def test_a_table_page_is_at_most_one_hundred_rows_of_the_whole_list():
    rows = _day_rows(1746)
    page, pag = scanner.table_page(rows, scanner.signal_columns(), None)
    assert len(page) == scanner.PAGE_ROWS == 100
    assert pag["rowsNumber"] == 1746 and pag["rowsPerPage"] == 100
    assert page == rows[:100]                       # the builder's own order


def test_a_sorted_page_is_sorted_over_the_whole_day_not_the_page():
    rows = _day_rows(1746)
    page, pag = scanner.table_page(rows, scanner.signal_columns(),
                                   {"sortBy": "credit", "descending": True})
    assert [r["id"] for r in page[:3]] == ["s1745", "s1744", "s1743"]
    assert pag["sortBy"] == "credit"


def test_what_reaches_the_browser_is_a_small_share_of_the_day():
    import json
    rows = _day_rows(1746)
    page, _ = scanner.table_page(rows, scanner.signal_columns(), None)
    assert len(json.dumps(page)) * 15 < len(json.dumps(rows))


def test_the_tables_are_built_for_server_side_paging():
    import inspect
    src = inspect.getsource(scanner.render)
    # rows_number is the switch (kit._pagination), and the page size is fixed:
    # an "All" choice in the footer would ship every row again.
    assert "rows_number=0" in src
    assert 't._props["rows-per-page-options"] = [PAGE_ROWS]' in src
    assert 'table.on("request"' in src
    # The whole list is never assigned to a table.
    assert "table.rows = shown" not in src
    assert "table_page(" in src


def test_the_finder_pages_through_the_same_function():
    from pages import ui_kit
    from pages.options import swing
    rows = [{"id": i} for i in range(120)]
    assert swing.page_of(rows, [], {"page": 2}) == ui_kit.page_of(
        rows, [], {"page": 2}, page_size=swing.PAGE_SIZE)


def test_the_page_keeps_its_own_pagination_and_reasserts_it_over_the_tables():
    """Seen in a browser, not in the suite: a table announces its own pagination
    when it mounts (``update:pagination``, rowsNumber 0), and NiceGUI writes
    that over the element's. This page's first paint lands 50 ms after build,
    so the announcement arrived AFTER it and the footer read "1-0 of 0" over a
    hundred rows. The page therefore keeps the pagination it last sent and
    never reads it back from the table."""
    import inspect
    src = inspect.getsource(scanner.render)
    assert "_show_page(key, table, paging[key])" in src          # the repaint
    assert "_show_page(key, table, table.pagination)" not in src
    assert "table.on_pagination_change(" in src                   # the re-assert


# ── the Other-structures tables (structures_0dte / structures_swing) ────────
_STRUCT_SIG = {"id": "SPY_LONG_STRADDLE_2026-11-06_500_500", "symbol": "SPY",
               "type": "LONG_STRADDLE", "family": "VOLATILITY", "group": "STRADDLE",
               "strategy_label": "Long Straddle", "bias": "neutral",
               "legs": [{"side": "long", "kind": "call", "strike": 500,
                         "expiration": "2026-11-06"},
                        {"side": "long", "kind": "put", "strike": 500,
                         "expiration": "2026-11-06"}],
               "expiration": "2026-11-06", "dte": 7, "composite_score": 55,
               "grade": "Marginal", "max_profit": None, "unbounded_profit": True,
               "net_debit": 1080.0, "max_loss": 1082.6, "live": True}


def test_the_day_lists_are_the_three_tabs_then_the_two_structure_lists():
    """Appended: every reader that indexes the first three keeps its meaning."""
    assert scanner.DAY_LISTS == ("signals_0dte", "signals_swing",
                                 "signals_directional",
                                 "structures_0dte", "structures_swing")


def test_build_populate_builds_structure_rows_with_their_family():
    day_env = {"date": scanner.today_ct(), "signals_0dte": [], "signals_swing": [],
               "signals_directional": [],
               "structures_0dte": [],
               "structures_swing": [dict(_STRUCT_SIG, spans_earnings=True,
                                         earnings_date="2026-11-04")]}
    built = scanner._build_populate(day_env, {})
    row = built["rows"]["structures_swing"][0]
    assert row["symbol"] == "SPY" and row["_group"] == "STRADDLE"
    assert row["group_label"] == "Straddles and strangles"
    assert row["_earnings"] == "Earnings 11/04"
    assert built["rows"]["structures_0dte"] == []
    assert built["by_id"][_STRUCT_SIG["id"]]["type"] == "LONG_STRADDLE"
    # The day-union and checklist stamps every other table's rows carry.
    assert row["_stale"] is False and "seen_since" in row and "checks" in row


def test_a_straddle_is_analysis_only_and_a_dropped_butterfly_cannot_be_booked():
    fly = dict(_STRUCT_SIG, id="F1", type="BUTTERFLY_CALL", group="BUTTERFLY")
    day_env = {"date": scanner.today_ct(),
               "structures_swing": [_STRUCT_SIG, fly,
                                    dict(fly, id="F2", live=False,
                                         stale_since="2026-10-06T10:17:00")]}
    rows = {r["id"]: r for r in
            scanner._build_populate(day_env, {})["rows"]["structures_swing"]}
    assert rows[_STRUCT_SIG["id"]]["_allow_paper"] is False   # D1: analysis only
    assert rows["F1"]["_allow_paper"] is True
    assert rows["F2"]["_allow_paper"] is False and rows["F2"]["_stale"] is True


def test_a_day_union_from_before_the_lists_existed_paints_empty_tables():
    day_env = {"date": scanner.today_ct(), "signals_0dte": [], "signals_swing": [],
               "signals_directional": []}
    built = scanner._build_populate(day_env, {})
    assert built["rows"]["structures_0dte"] == []
    assert built["rows"]["structures_swing"] == []


def test_the_status_line_counts_the_structure_lists_as_live_signals():
    live = {"signals_0dte": [{}], "signals_swing": [], "signals_directional": [{}],
            "structures_0dte": [{}, {}], "structures_swing": [{}]}
    assert scanner.status_line(live).startswith("5 live signals")


def test_the_earnings_slot_shows_the_note_only_when_the_row_has_one():
    assert 'v-if="props.row._earnings"' in scanner._EARNINGS_SLOT
    assert ':label="props.row._earnings"' in scanner._EARNINGS_SLOT
    assert "{{ props.value }}" in scanner._EARNINGS_SLOT
    assert "style=" not in scanner._EARNINGS_SLOT


def test_the_checklist_candidate_finds_a_structure_row():
    day_env = {"date": scanner.today_ct(), "structures_swing": [_STRUCT_SIG]}
    built = scanner._build_populate(day_env, {})
    cand = scanner.checklist_candidate_for(_STRUCT_SIG["id"], built["by_id"],
                                           built["rows"])
    assert cand is not None
