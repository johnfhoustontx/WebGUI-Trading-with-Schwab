from pages.options import matrix


def test_matrix_columns_are_sortable():
    cols = matrix.matrix_columns()
    fields = {c["field"] for c in cols}
    for f in ("symbol", "spot", "day_pct", "n_signals", "n_alerts", "signal_label", "hotness"):
        assert f in fields
    assert all(c["sortable"] for c in cols)


def test_matrix_rows_formats_and_stamps_classes():
    payload = {"rows": [{
        "symbol": "SPY", "spot": 101.0, "day_pct": 1.2, "trend_state": "up",
        "trend_dir": 0.6, "call_accel": "hot", "put_accel": "cool", "pc_ratio": 0.5,
        "net_prem_m": 2.0, "flip": 100.0, "gex_regime": "above", "n_signals": 3,
        "n_alerts": 2, "signal": "buy", "signal_strength": 2, "hotness": 12}]}
    rows = matrix.matrix_rows(payload)
    r = rows[0]
    assert r["symbol"] == "SPY"
    assert r["_signal_class"]
    assert r["_daypct_class"]
    assert r["_regime_class"]
    assert r["signal_label"] == "Buy"
    assert r["trend"]           # an arrow glyph
    assert r["_trend_class"]


def test_matrix_rows_empty_and_none_payload():
    assert matrix.matrix_rows({}) == []
    assert matrix.matrix_rows(None) == []
    assert matrix.matrix_rows({"rows": []}) == []


def test_signal_class_maps_all_states():
    for s in ("buy", "neutral", "sell", "bogus"):
        assert isinstance(matrix.signal_class(s), str) and matrix.signal_class(s)
    assert matrix.signal_class("bogus") == matrix.signal_class("neutral")


def test_daypct_class_sign():
    assert matrix.daypct_class(1.0) != matrix.daypct_class(-1.0)
    assert matrix.daypct_class(None) == matrix.daypct_class(0.0)


def test_matrix_rows_degraded_row_has_defaults():
    # a row with mostly-missing fields must not crash + get sane defaults
    rows = matrix.matrix_rows({"rows": [{"symbol": "AAPL"}]})
    r = rows[0]
    assert r["symbol"] == "AAPL"
    assert r["signal_label"] == "Neutral"
    assert r["gex_regime"] == "na"
    assert r["n_signals"] == 0


def test_signal_summary_counts_by_signal():
    payload = {"rows": [
        {"signal": "buy"}, {"signal": "buy"}, {"signal": "sell"},
        {"signal": "neutral"}, {"signal": "neutral"}, {"signal": "neutral"}]}
    assert matrix.signal_summary(payload) == {"buy": 2, "neutral": 3, "sell": 1}


def test_signal_summary_empty_and_unknown_falls_to_neutral():
    assert matrix.signal_summary({}) == {"buy": 0, "neutral": 0, "sell": 0}
    assert matrix.signal_summary(None) == {"buy": 0, "neutral": 0, "sell": 0}
    # unknown/missing signal is bucketed as neutral so the counts sum to the row total
    assert matrix.signal_summary({"rows": [{"signal": "bogus"}, {}]}) \
        == {"buy": 0, "neutral": 2, "sell": 0}


def test_status_text_leaves_the_clock_to_the_header():
    """⚠ CHANGED 2026-09-19: this asserted ``"updated 5:03 PM" in text``.

    The page kit's header carries an ``Updated`` stamp read from the view's own
    ``:ts`` side key — the time the publisher last confirmed the view current —
    and two clocks a few pixels apart, one from the payload and one from the
    key, can disagree about one board. The status line is counts only now. The
    Central-time conversion this guarded lives in ``ui_kit.freshness``, pinned
    by ``test_ui_kit.py::test_freshness_reads_central_time``.
    """
    text = matrix.status_text({"rows": [{}], "session_date": "2026-07-20",
                               "ts": "2026-07-20T22:03:00+00:00"})
    assert "updated" not in text
    # Vacuity guard: the line must still SAY something about the board.
    assert "session 2026-07-20" in text


def test_the_board_is_a_scheduled_view_with_a_stale_stamp():
    """``options:matrix`` is published on the autoscan cadence, so its age is a
    real reading and the header stamp turns amber past the nav badge's own
    threshold. An on-demand view would leave ``stale`` off."""
    import inspect
    src = inspect.getsource(matrix.render)
    assert 'kit.header(screen_names.name("/options/matrix"), view=VIEW, stale=True)' in src


# --- ETH-eligible badge (E2) -------------------------------------------------
# The badge's job is to keep the ~38 non-eligible symbols from reading as
# stale/broken at 07:00 CT, when only the ~7 eligible names have live rows.
def test_matrix_rows_stamps_the_eth_flag_and_class():
    rows = matrix.matrix_rows({"rows": [
        {"symbol": "NVDA", "eth_eligible": True},
        {"symbol": "KO", "eth_eligible": False},
    ]})
    by = {r["symbol"]: r for r in rows}
    assert by["NVDA"]["_eth"] is True
    assert by["NVDA"]["_eth_class"] == matrix.ETH_BADGE_CLASS
    assert by["KO"]["_eth"] is False


def test_matrix_rows_eth_absent_is_false():
    """A payload cached before the field existed (Redis persists the view across a
    service restart) must simply show no badge."""
    rows = matrix.matrix_rows({"rows": [{"symbol": "SPY"}]})
    assert rows[0]["_eth"] is False


def test_eth_badge_class_is_a_muted_static_tailwind_class():
    """Finite-set → fixed Tailwind class (the page's data-driven-color rule); and
    it stays visually quiet, since most rows carry it on a post-activation day."""
    cls = matrix.ETH_BADGE_CLASS
    # No runtime-built colour: named palette classes only, never a hex/rgba/var
    # arbitrary (the documented Tailwind JIT trap). A `text-[10px]` SIZE is fine.
    assert "#" not in cls and "rgba(" not in cls and "var(" not in cls
    assert "slate" in cls              # muted, not a loud accent colour


def test_symbol_slot_renders_the_badge_conditionally():
    slot = matrix._SYMBOL_SLOT
    assert "props.row._eth" in slot            # v-if gate
    assert "props.row._eth_class" in slot      # stamped :class, no inline style
    assert ":style=" not in slot


# ── column labels name the reading, not the field ────────────────────────────
def test_column_labels_say_what_the_cell_holds():
    labels = [c["label"] for c in matrix.matrix_columns()]
    assert labels == ["Symbol", "Price", "Day %", "Trend", "Call flow",
                      "Put flow", "P/C", "Net premium $M", "Vs flip",
                      "Open signals", "Flow alerts", "Signal", "Score"]


def test_the_call_and_put_columns_say_they_are_FLOW_not_a_price():
    """They hold call/put ACCELERATION arrows (hot / cool / steady / flat). A
    header reading just "Call" gives a reader every reason to expect a price or
    a volume in the cell under it."""
    labels = {c["name"]: c["label"] for c in matrix.matrix_columns()}
    assert labels["call_accel_disp"] == "Call flow"
    assert labels["put_accel_disp"] == "Put flow"


def test_the_signal_COUNT_and_the_signal_VERDICT_no_longer_collide():
    """``Sig`` (a count of live scanner signals) sat two columns from ``Signal``
    (the buy/neutral/sell verdict). The count is what got renamed: /desk's board
    panel already prints SIGNAL for this verdict, and a second name for it would
    be the drift the earlier passes closed."""
    labels = {c["name"]: c["label"] for c in matrix.matrix_columns()}
    assert labels["n_signals"] == "Open signals"
    assert labels["n_alerts"] == "Flow alerts"
    assert labels["signal_label"] == "Signal"


def test_the_labels_the_desk_also_prints_use_the_desks_words():
    """One quantity, two screens, one word — the invariant the Desk pass was
    built around. These four are the overlap between this table and /desk's
    Opportunity Board panel."""
    from pages import desk
    labels = {c["label"] for c in matrix.matrix_columns()}
    for shared in ("SYMBOL", "SIGNAL", "SCORE"):
        assert shared in desk.BOARD_HEADS
        assert shared.title() in labels or shared.capitalize() in labels
    assert "NET PREMIUM" in desk.BOARD_HEADS
    assert "Net premium $M" in labels      # the unit rides along: a bare number


def test_the_waiting_line_is_the_ONE_copy_every_screen_shows():
    """Three screens print this sentence. ``desk`` imports both this module and
    ``flow``, so neither can import back — which is why it lives in a leaf both
    can reach rather than being restated a third time."""
    from pages import copy as shared_copy
    from pages import desk
    from pages.options import flow
    from html import unescape
    assert matrix.status_text(None) == shared_copy.WAITING_OPTIONS
    assert matrix.status_text({}) == shared_copy.WAITING_OPTIONS
    assert desk.WAITING_OPTIONS == shared_copy.WAITING_OPTIONS
    html, _data, _known = flow.fragment(None, None, None, flow._picks.start(), linked=False)
    assert shared_copy.WAITING_OPTIONS in unescape(html)
    assert "service" not in shared_copy.WAITING_OPTIONS.lower()


def test_the_board_help_calls_the_columns_what_the_screen_calls_them():
    """Present-and-absent, the pair that catches a rename which reached the
    screen and stopped at the hover guide."""
    import page_help
    text = page_help.HELP_MD["/options/matrix"]
    for want in ("Call flow", "Put flow", "Vs flip", "Open signals",
                 "Flow alerts", "Score"):
        assert want in text, want
    for gone in ("**GEX** regime", "a **hotness** score", "spot,"):
        assert gone not in text, gone


# ── the symbol opens its dossier (private app only) ──────────────────────────
def test_dossier_route_names_the_dossier_for_a_clean_symbol():
    assert matrix.dossier_route("MU") == "/symbol?symbol=MU"
    assert matrix.dossier_route(" mu ") == "/symbol?symbol=MU"


def test_dossier_route_quotes_an_index_symbol():
    """``$`` is legal in a ticker and a URL meta-character."""
    assert matrix.dossier_route("$SPX") == "/symbol?symbol=%24SPX"


def test_dossier_route_refuses_what_the_allow_list_refuses():
    """A row value is never interpolated into a URL unchecked."""
    for bad in ("", None, "MU&x=1", "MU?symbol=X", "../desk", "TOOLONGSYM",
                "MU SPY", "<b>"):
        assert matrix.dossier_route(bad) is None, bad


def test_matrix_rows_stamp_the_cleaned_symbol_only_when_it_passes():
    rows = matrix.matrix_rows({"rows": [{"symbol": "MU"}, {"symbol": "MU&x"},
                                        {}]})
    assert [r["_dossier"] for r in rows] == ["MU", None, None]


def test_the_plain_symbol_slot_draws_no_affordance():
    """What the public screen mounts: exactly today's cell."""
    slot = matrix.symbol_slot(linked=False)
    assert slot == matrix._SYMBOL_SLOT
    assert "$emit" not in slot and "cursor-pointer" not in slot


def test_the_linked_symbol_slot_emits_only_for_a_cleaned_symbol():
    slot = matrix.symbol_slot(linked=True)
    assert f"$parent.$emit('{matrix.DOSSIER_EVENT}', props.row._dossier)" in slot
    assert 'v-if="props.row._dossier"' in slot     # an unclean row stays plain
    assert "v-else" in slot
    assert matrix.DOSSIER_LINK_CLASS in slot
    assert "props.row._eth" in slot                 # the ETH badge survives
    assert ":style=" not in slot and "style=" not in slot


def test_the_link_class_is_tailwind_with_no_named_palette_colour():
    cls = matrix.DOSSIER_LINK_CLASS
    assert "cursor-pointer" in cls
    for named in ("slate", "blue", "sky", "emerald", "rose", "gray", "indigo"):
        assert named not in cls, named
