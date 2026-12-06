"""Tests for the Swing Scanner page (Tier-3 reader).

The scan pipeline (``screen_spreads`` + ``build_iron_condors`` +
``score_all_signals``, plus ``assign_ids``) moved to
``services/options_svc/compute.swing_scan`` — see that service's tests. The page
now only converts the credit-% input to a fraction (``pct_to_fraction``),
enqueues a ``swing_scan`` command, and reads the result from the Redis bus. So
the page must import NO engine / proxy / scoring code.
"""
from pages.options.theme import NEG_HEX, POS_HEX  # noqa: F401
import datetime as dt
import inspect

import pytest

import bus_client
from pages.options import swing


def test_render_callable():
    assert callable(swing.render)


def test_pct_to_fraction():
    # screen_spreads expects a fraction (0.10), not a percent (10) — regression guard.
    assert swing.pct_to_fraction(10) == 0.10
    assert swing.pct_to_fraction(0) == 0.0


def test_page_imports_no_engine_or_proxy():
    """Regression: the Tier-3 page must not pull in engine / proxy / scoring code."""
    for attr in ("proxy", "scanner_engine", "run_iv_analysis", "scoring",
                 "engines", "OPTIONS_SCANNER", "sys", "assign_ids", "_swing_scan"):
        assert not hasattr(swing, attr), f"swing.py still references {attr}"
    # Also guard the literal import lines so the strings never creep back.
    src = inspect.getsource(swing)
    for forbidden in ("scanner_engine", "OPTIONS_SCANNER", "options_scoring",
                      "import proxy", "run_iv_analysis", "import scoring",
                      "from . import engines", "_swing_scan"):
        assert forbidden not in src, f"swing.py must not reference {forbidden!r}"


# The eight ``status_text`` tests were removed with the function (2026-09-13,
# Strategy Finder redesign): the count line now lives in the summary strip,
# ``finder_view.summary_facts``, whose tests carry the same cases - the quality
# cut, the volatility drop as its own sentence, both together, and a payload
# written before ``vol_filtered`` existed.

def test_status_text_moved_to_the_summary_strip():
    assert not hasattr(swing, "status_text")


def test_family_options_alias_is_gone():
    """The chips read finder_view.GROUPS directly; nothing else needed the alias."""
    assert not hasattr(swing, "_FAMILY_OPTIONS")


def test_scan_params_send_no_families():
    """Every scan builds all seven groups; the chips filter on the page. The
    service's ``families=None`` default is what builds them all."""
    params = swing.scan_params(" spy ", 7, 14.0, {"put_d_min": -0.2, "put_d_max": -0.1,
                                                  "call_d_min": 0.1, "call_d_max": 0.2}, 10)
    assert params == {"symbol": "SPY", "dte_min": 7, "dte_max": 14,
                      "put_d_min": -0.2, "put_d_max": -0.1,
                      "call_d_min": 0.1, "call_d_max": 0.2, "min_cr_fraction": 0.10}
    assert "families" not in params


def test_scan_params_tolerate_an_empty_symbol_box():
    params = swing.scan_params(None, 0, 120, {"put_d_min": -0.2, "put_d_max": -0.1,
                                              "call_d_min": 0.1, "call_d_max": 0.2}, 10)
    assert params["symbol"] == ""


_FLY = {"id": "fly", "type": "BUTTERFLY_CALL", "group": "BUTTERFLY",
        "strategy_label": "Call Butterfly", "composite_score": 72.1, "grade": "Good",
        "expiration": "2026-10-16", "dte": 30, "net_debit": 120.0, "max_profit": 374.8,
        "max_loss": 125.2, "pop_pct": 31.5, "underlying_price": 100.0,
        "legs": [{"side": "long", "kind": "call", "strike": 95.0, "qty": 1},
                 {"side": "short", "kind": "call", "strike": 100.0, "qty": 2},
                 {"side": "long", "kind": "call", "strike": 105.0, "qty": 1}],
        "payoff_curve": [[90, -120], [100, 380], [110, -120]]}
_NAKED = {"id": "sp", "type": "SHORT_PUT", "group": "DIRECTIONAL", "composite_score": 60.0,
          "grade": "Marginal", "net_credit": 240.0, "max_profit": 240.0,
          "max_loss": 10866.0, "unbounded_loss": True}


def test_finder_rows_wire_the_real_classes_and_paper_gate():
    from pages.options import scanner, strategy_table
    rows = {r["id"]: r for r in swing.finder_rows([_FLY, _NAKED])}
    assert rows["fly"]["_score_class"] == scanner.score_zone_class(72.1)
    assert rows["fly"]["_grade_class"] == strategy_table.grade_class("Good")
    assert rows["fly"]["_allow_paper"] is True
    assert rows["sp"]["_allow_paper"] is False      # naked shorts: analysis only
    assert rows["sp"]["_grade_class"] == strategy_table.grade_class("Marginal")


def test_list_rows_name_the_strikes_the_card_does():
    """The list's Strikes cell is the same legs line the top-pick card prints."""
    from pages.options import strategy_table
    rows = {r["id"]: r for r in swing.finder_rows([_FLY, _NAKED])}
    strikes = rows["fly"]["strikes"].replace(" ", " ")
    assert strikes == strategy_table.legs_summary(_FLY["legs"])
    assert strikes == swing.card_view(_FLY)["legs"] == "L 95.00C / S 2×100.00C / L 105.00C"


def test_a_calendar_row_names_its_back_month():
    from pages.options import strategy_table
    cal = {**_FLY, "id": "cal", "type": "CALENDAR_PUT",
           "legs": [{"side": "short", "kind": "put", "strike": 220.0,
                     "expiration": "2026-09-21", "qty": 1},
                    {"side": "long", "kind": "put", "strike": 220.0,
                     "expiration": "2026-10-16", "qty": 1}]}
    (row,) = swing.finder_rows([cal])
    strikes = row["strikes"].replace(" ", " ")
    assert strikes == strategy_table.legs_summary(cal["legs"]) == "S 220.00P / L 220.00P 2026-10-16"


def test_card_view_adds_legs_and_the_paper_gate():
    from pages.options import strategy_table
    card = swing.card_view(_FLY)
    assert card["legs"] == strategy_table.legs_summary(_FLY["legs"]) == "L 95.00C / S 2×100.00C / L 105.00C"
    assert card["allow_paper"] is True and card["title"] == "Call Butterfly"
    assert card["score_class"] == swing.finder_rows([_FLY])[0]["_score_class"]
    assert card["grade_class"] == strategy_table.grade_class("Good")
    assert swing.card_view(_NAKED)["allow_paper"] is False


def test_scanning_text_names_the_symbol_being_scanned():
    assert swing.scanning_text("spy") == "Scanning SPY…"
    assert swing.scanning_text("") == "Scanning…"


def test_empty_line_before_any_scan():
    assert swing.EMPTY_PROMPT == "Enter a symbol and press Scan to rank every strategy for it."


def test_render_paints_a_cached_scan():
    """A published payload paints cards, chips and the list without raising."""
    from nicegui import ui

    bus_client.reset()
    payload = {"symbol": "SPY", "signals": [_FLY, _NAKED], "filtered_out": 2,
               "vol_filtered": 0, "view": {"direction": "neutral", "conviction": 0.2,
                                           "vol_regime": "mid"}}
    bus_client.bus().cache_set("cache:options:swing", payload)
    with ui.card():
        swing.render()


# --------------------------------------------------------------- page wiring
# Driven through the real widgets in a slot context: each control's value is set
# the way a browser change sets it, which runs the page's change handlers.

def _render_page(payload=None):
    from nicegui import ui

    bus_client.reset()
    if payload is not None:
        bus_client.bus().cache_set("cache:options:swing", payload)
    with ui.card() as card:
        swing.render()
    return card


def _widgets(card, kind):
    return [e for e in card.descendants() if isinstance(e, kind)]


def _number(card, label):
    from nicegui import ui
    (n,) = [e for e in _widgets(card, ui.number)
            if label in (e.props.get("label"), e.props.get("aria-label"))]
    return n


def _buttons(card):
    from nicegui import ui
    return {getattr(b, "text", ""): b for b in _widgets(card, ui.button)}


def _panel_actions(card):
    """Every button in the detail panel's footer (its Calculator is not a card's):
    the row the panel's own "Paper trade" sits in."""
    from nicegui import ui
    (paper,) = [w for w in _widgets(card, ui.button) if getattr(w, "text", "") == "Paper trade"]
    return list(paper.parent_slot.parent.descendants())


def _scan_bar(card):
    """The row the scan controls sit in, named through the Symbol field rather
    than by class: the field's column, then its parent. So every assertion below
    is about WHERE a control is, not about which classes the frame happens to
    write this month."""
    from nicegui import ui
    symbol = _widgets(card, ui.input)[0]
    return symbol.parent_slot.parent.parent_slot.parent


def _click(element, card):
    from nicegui.events import GenericEventArguments
    (listener,) = [l for l in element._event_listeners.values()
                   if l.type.split(".")[0] == "click"]
    # NiceGUI runs a handler inside the SENDER's parent slot (events.handle_event),
    # which is what decides where anything the handler builds is mounted.
    with element.parent_slot:
        listener.handler(GenericEventArguments(sender=element, client=element.client,
                                               args=None))


_PAYLOAD = {"symbol": "SPY", "signals": [_FLY, _NAKED], "filtered_out": 0,
            "vol_filtered": 0, "view": {"direction": "neutral"}}


def _segment(card, options):
    """The pill buttons of one segmented group, by label, and the active label."""
    buttons = {k: v for k, v in _buttons(card).items() if k in options}
    assert set(buttons) == set(options)
    on = swing.SEG_ON.split()[0]
    active = [k for k, b in buttons.items() if on in b._classes]
    assert len(active) <= 1
    return buttons, (active[0] if active else None)


_EXPIRY = [label for label, _lo, _hi in swing.fv.EXPIRY_PRESETS]
_RISK = list(swing.fv.RISK_STYLES)


def test_the_scan_bar_uses_pill_groups_not_quasar_toggles():
    from nicegui import ui
    card = _render_page()
    assert _widgets(card, ui.toggle) == []
    for options in (_EXPIRY, _RISK):
        buttons, _active = _segment(card, options)
        for b in buttons.values():
            assert "no-caps" in b.props and "font-normal" in b._classes


def test_scan_bar_groups_share_one_label_style():
    """Symbol, Expiry and Risk style each carry the same EYEBROW label above the
    control, rather than a q-field floating label beside a bare toggle.

    ⚠ Re-aimed from the whole page to the scan BAR (2026-09-20). It read
    "the first three eyebrows anywhere in the render", and the kit's status line
    - the same EYEBROW class, built above the bar - stopped that being the bar's
    three. The bar is what the assertion always meant, so scoping it is the
    stronger form, not a weaker one."""
    from nicegui import ui
    from pages.options import theme
    card = _render_page()
    eyebrows = [e.text for e in _scan_bar(card).descendants()
                if isinstance(e, ui.label) and theme.EYEBROW.split()[0] in e._classes]
    assert eyebrows[:3] == ["Symbol", "Expiry", "Risk style"]
    symbol = _widgets(card, ui.input)[0]
    assert "label" not in symbol.props


def test_an_expiry_preset_writes_both_boxes_and_a_hand_edit_clears_it():
    card = _render_page()
    buttons, active = _segment(card, _EXPIRY)
    assert active == "All"
    _click(buttons["2–6 wk"], card)
    assert (_number(card, "DTE min").value, _number(card, "DTE max").value) == (14, 42)
    assert _segment(card, _EXPIRY)[1] == "2–6 wk"
    _number(card, "DTE max").value = 50
    assert _segment(card, _EXPIRY)[1] is None
    _number(card, "DTE max").value = 42
    assert _segment(card, _EXPIRY)[1] == "2–6 wk"


def test_a_risk_style_writes_the_delta_fields_and_a_hand_edit_shows_custom():
    from nicegui import ui
    card = _render_page()
    buttons, active = _segment(card, _RISK)
    (custom,) = [e for e in _widgets(card, ui.label) if e.text == "Custom"]
    assert active == "Balanced" and not custom.visible
    _click(buttons["Aggressive"], card)
    assert _number(card, "Put Δ min").value == -0.30
    assert _number(card, "Call Δ max").value == 0.30
    assert _segment(card, _RISK)[1] == "Aggressive" and not custom.visible
    _number(card, "Call Δ max").value = 0.27
    assert _segment(card, _RISK)[1] is None and custom.visible
    assert "Custom" not in _buttons(card)           # never a choosable value


def test_the_split_bar_marks_its_zero_point():
    card = _render_page(_PAYLOAD)
    (grid,) = [e for e in card.descendants() if "grid" in e._classes]
    ticks = [e for e in grid.descendants() if swing.SPLIT_TICK.split()[0] in e._classes]
    assert ticks and all(set(swing.SPLIT_TICK.split()) <= set(t._classes) for t in ticks)


def test_the_card_payoff_shape_is_centred():
    from nicegui import ui
    card = _render_page(_PAYLOAD)
    (grid,) = [e for e in card.descendants() if "grid" in e._classes]
    shapes = [e for e in grid.descendants() if isinstance(e, ui.html)]
    assert shapes and all("self-center" in e._classes for e in shapes)
    assert all('width="280"' in e.content for e in shapes)


def test_the_advanced_expansion_is_light():
    from nicegui import ui
    card = _render_page()
    (adv,) = _widgets(card, ui.expansion)
    assert "finder-advanced" in adv._classes and "dense" in adv.props
    assert ".finder-advanced .q-focus-helper" in swing.FINDER_CSS


def test_chips_filter_the_list_and_cards_without_a_scan(monkeypatch):
    from nicegui import ui
    card = _render_page(_PAYLOAD)
    sent = []
    monkeypatch.setattr(bus_client, "request", lambda *a, **k: sent.append(a))
    (table,) = _widgets(card, ui.table)
    assert {r["id"] for r in table.rows} == {"fly", "sp"}

    _click(_buttons(card)["Butterflies & condors 1"], card)
    assert [r["id"] for r in table.rows] == ["fly"]
    _click(_buttons(card)["All 2"], card)
    assert {r["id"] for r in table.rows} == {"fly", "sp"}
    assert sent == []                            # filtering never rescans


def test_scan_clears_the_old_result_and_shows_placeholders(monkeypatch):
    from nicegui import ui
    card = _render_page(_PAYLOAD)
    sent = []
    monkeypatch.setattr(bus_client, "request", lambda *a, **k: sent.append(a))
    (table,) = _widgets(card, ui.table)
    assert table.rows
    symbol = _widgets(card, ui.input)[0]
    symbol.value = "qqq"
    _click(_buttons(card)["Scan"], card)
    assert table.rows == []
    assert sent and sent[0][1]["args"]["symbol"] == "QQQ"
    (grid,) = [e for e in card.descendants() if "grid" in e._classes]
    texts = [e.text for e in grid.descendants() if isinstance(e, ui.label)]
    assert texts == ["Scanning QQQ…"] * 4


def test_render_graceful_empty_cache():
    """render() must paint without crashing when the bus cache is empty
    (options service cold) — the Tier-3 graceful-empty path. Mirrors the header
    page test: rendering inside a slot context is enough to exercise the widget
    wiring + the initial fetch-free paint.
    """
    from nicegui import ui

    bus_client.reset()  # fresh empty fakeredis cache (no service writes)
    assert bus_client.read("options:swing") is None  # confirm empty
    with ui.card():
        swing.render()  # must not raise


def test_delta_band_expander_does_not_claim_credit_spreads_only():
    """The delta bands now bind every short leg the Finder sells - the naked short
    put/call, the short strangle and the covered call or collar call as well as
    PCS/CCS - so the expander must not be labelled as a credit-spread control."""
    src = inspect.getsource(swing)
    assert "Advanced — credit spreads" not in src
    assert "Advanced — delta bands and credit floor" in src


def _fire_scan_timeout(card):
    from nicegui import ui
    (timer,) = [t for t in card.descendants()
                if isinstance(t, ui.timer) and t.interval == swing.SCAN_TIMEOUT_SEC]
    with card:
        timer.callback()


def test_a_scan_that_never_comes_back_on_a_cold_feed_says_so(monkeypatch):
    """Nothing has published this session: one still card names the cold feed,
    and the status line says what to do - never four cards pulsing forever."""
    from nicegui import ui
    from pages import copy
    card = _render_page()
    monkeypatch.setattr(bus_client, "request", lambda *a, **k: None)
    (empty,) = [e for e in _widgets(card, ui.label) if e.text == swing.EMPTY_PROMPT]
    assert empty.visible
    _click(_buttons(card)["Scan"], card)
    assert not empty.visible
    _fire_scan_timeout(card)
    assert _placeholder_texts(card) == [copy.WAITING_OPTIONS]
    assert not [e for e in _still_cards(card) if "animate-pulse" in e._classes]
    assert [e for e in _widgets(card, ui.label) if e.text == swing.SCAN_SLOW]


def _fire_poll(card):
    from nicegui import ui
    (timer,) = [t for t in card.descendants()
                if isinstance(t, ui.timer) and t.interval == 2.0]
    with card:
        timer.callback()


def _publish(payload):
    bus_client.bus().cache_set("cache:options:swing", payload)


def _still_cards(card):
    (grid,) = [e for e in card.descendants() if "grid" in e._classes]
    return list(grid.default_slot.children)


def _placeholder_texts(card):
    from nicegui import ui
    (grid,) = [e for e in card.descendants() if "grid" in e._classes]
    return [e.text for e in grid.descendants() if isinstance(e, ui.label)]


def _scan(card, monkeypatch, symbol):
    from nicegui import ui
    monkeypatch.setattr(bus_client, "request", lambda *a, **k: None)
    _widgets(card, ui.input)[0].value = symbol
    _click(_buttons(card)["Scan"], card)


def test_a_slow_scan_says_it_is_still_coming_and_keeps_waiting(monkeypatch):
    from nicegui import ui
    card = _render_page(_PAYLOAD)
    (table,) = _widgets(card, ui.table)
    _scan(card, monkeypatch, "msft")
    _fire_scan_timeout(card)
    (status,) = [e for e in _widgets(card, ui.label) if e.text == swing.SCAN_SLOW]
    assert swing.SCAN_SLOW == (
        "The scan is taking longer than expected. It will appear here if it "
        "finishes; if nothing arrives, check System Status and scan again.")
    # ONE still card, not four pulsing placeholders that would pulse forever
    # when the scan never publishes (service down, handler raised).
    assert _placeholder_texts(card) == ["No result for MSFT yet."]
    assert len(_still_cards(card)) == 1
    assert "animate-pulse" not in _still_cards(card)[0]._classes
    assert table.rows == []
    assert table.props["no-data-label"] == "No result for MSFT yet."
    # ... and the late result still lands.
    _publish({**_PAYLOAD, "symbol": "MSFT"})
    _fire_poll(card)
    assert {r["id"] for r in table.rows} == {"fly", "sp"} and status.text == ""


def test_a_result_for_another_symbol_never_lands_under_the_scan(monkeypatch):
    """Scan AAPL, then quickly MSFT: AAPL's result (or another tab's scan) must
    not paint under the MSFT request."""
    from nicegui import ui
    card = _render_page(_PAYLOAD)
    (table,) = _widgets(card, ui.table)
    _scan(card, monkeypatch, "MSFT")
    _publish({**_PAYLOAD, "symbol": "AAPL"})
    _fire_poll(card)
    assert table.rows == []
    assert _placeholder_texts(card) == ["Scanning MSFT…"] * 4
    _publish({**_PAYLOAD, "symbol": "MSFT", "signals": [_FLY]})
    _fire_poll(card)
    assert [r["id"] for r in table.rows] == ["fly"]
    # No scan waiting any more: any new result paints, as before.
    _publish({**_PAYLOAD, "symbol": "QQQ"})
    _fire_poll(card)
    assert {r["id"] for r in table.rows} == {"fly", "sp"}


def _panel(card):
    (col,) = [e for e in card.descendants()
              if "w-11" in e._classes or "w-[360px]" in e._classes]
    return col


def _row_click(card, sig_id):
    from nicegui import ui
    from nicegui.events import GenericEventArguments
    (table,) = _widgets(card, ui.table)
    (listener,) = [l for l in table._event_listeners.values() if l.type == "rowClick"]
    with card:
        listener.handler(GenericEventArguments(sender=table, client=table.client,
                                               args=[{}, {"id": sig_id}, 0]))


def test_the_detail_panel_starts_collapsed_and_opens_on_the_first_selection():
    card = _render_page(_PAYLOAD)
    assert "w-11" in _panel(card)._classes          # collapsed at build
    _row_click(card, "fly")
    assert "w-11" not in _panel(card)._classes and "w-[360px]" in _panel(card)._classes


def test_every_selection_reopens_a_collapsed_panel():
    """A click that updates a collapsed panel invisibly reads as broken."""
    card = _render_page(_PAYLOAD)
    _row_click(card, "fly")
    (toggle,) = [b for b in _widgets(card, __import__("nicegui").ui.button)
                 if b.props.get("icon") == "last_page"]
    _click(toggle, card)                             # the user collapses it
    assert "w-11" in _panel(card)._classes
    (grid,) = [e for e in card.descendants() if "grid" in e._classes]
    first_card = next(iter(grid.default_slot.children))
    _click(first_card, card)                         # selecting a card reopens
    assert "w-[360px]" in _panel(card)._classes


def test_a_new_scan_clears_the_detail_panel(monkeypatch):
    from nicegui import ui
    from pages.options import detail
    card = _render_page(_PAYLOAD)
    _row_click(card, "fly")
    placeholder = [e for e in _widgets(card, ui.label) if e.text == detail._PLACEHOLDER]
    assert not placeholder
    _scan(card, monkeypatch, "MSFT")
    assert [e for e in _widgets(card, ui.label) if e.text == detail._PLACEHOLDER]


def test_the_card_paper_dialog_survives_a_repaint():
    """ui.dialog mounts on the client layout but leaves a CANARY in the slot it
    was built from, and deletes itself when that canary is collected. Built from
    a pick card, the next repaint (picks_grid.clear()) would close an open dialog
    under the user's hands."""
    import gc
    from nicegui import ui
    card = _render_page(_PAYLOAD)
    client = card.client
    before = {id(e) for e in client.elements.values() if isinstance(e, ui.dialog)}
    _click(_buttons(card)["Paper"], card)
    (dialog,) = [e for e in client.elements.values()
                 if isinstance(e, ui.dialog) and id(e) not in before]
    _click(_buttons(card)["Butterflies & condors 1"], card)   # repaints the cards
    _click(_buttons(card)["All 2"], card)
    gc.collect()
    assert not dialog.is_deleted


def test_the_list_says_why_it_is_empty(monkeypatch):
    from nicegui import ui
    empty = {"symbol": "SPY", "signals": [], "filtered_out": 4, "vol_filtered": 0}
    card = _render_page(empty)
    (table,) = _widgets(card, ui.table)
    assert table.props["no-data-label"] == swing.fv.no_data_label(empty)
    _scan(card, monkeypatch, "qqq")
    assert table.props["no-data-label"] == "Scanning QQQ…"


def test_a_quote_in_the_symbol_cannot_break_the_empty_label(monkeypatch):
    from nicegui import ui
    card = _render_page()
    (table,) = _widgets(card, ui.table)
    _scan(card, monkeypatch, 'a"b c')
    assert table.props["no-data-label"] == 'Scanning A"B C…'


def test_the_same_symbol_with_another_range_waits_for_its_own_result(monkeypatch):
    """SPY 1-2 wk then SPY 1-3 mo: the 1-2 wk result must not paint as the 1-3 mo
    scan. The handler echoes the request as ``params``."""
    from nicegui import ui
    card = _render_page(_PAYLOAD)
    (table,) = _widgets(card, ui.table)
    sent = []
    monkeypatch.setattr(bus_client, "request", lambda d, cmd: sent.append(cmd["args"]))
    _click(_buttons(card)["1–2 wk"], card)
    _click(_buttons(card)["Scan"], card)
    wk = sent[-1]
    _click(_buttons(card)["1–3 mo"], card)
    _click(_buttons(card)["Scan"], card)
    mo = sent[-1]
    assert (wk["dte_min"], mo["dte_min"]) == (7, 30)
    _publish({**_PAYLOAD, "signals": [_NAKED], "params": wk})
    _fire_poll(card)
    assert table.rows == []                         # not the scan being waited on
    _publish({**_PAYLOAD, "signals": [_FLY], "params": mo})
    _fire_poll(card)
    assert [r["id"] for r in table.rows] == ["fly"]


def test_the_list_badge_shows_the_rounded_score():
    from nicegui import ui
    card = _render_page({**_PAYLOAD, "signals": [{**_FLY, "composite_score": 72.5}]})
    (table,) = _widgets(card, ui.table)
    assert table.rows[0]["score_text"] == "73"
    assert "props.row.score_text" in swing._SCORE_SLOT


# ------------------------------------------------------------ the symbol box
# The box used to start at SPY whatever the painted result was, so returning to
# the page after an NVDA scan showed "SPY" above NVDA's ideas.

def test_initial_symbol_is_the_painted_scan_s_symbol():
    assert swing.initial_symbol({"symbol": "NVDA"}) == "NVDA"
    assert swing.initial_symbol({"symbol": " qqq "}) == "QQQ"


def test_initial_symbol_falls_back_to_spy_with_nothing_painted():
    assert swing.initial_symbol(None) == "SPY"
    assert swing.initial_symbol({}) == "SPY"
    assert swing.initial_symbol({"symbol": ""}) == "SPY"
    assert swing.initial_symbol({"symbol": None}) == "SPY"
    assert swing.initial_symbol({"symbol": 5}) == "SPY"


def test_the_symbol_box_starts_on_the_cached_scan():
    from nicegui import ui
    card = _render_page({**_PAYLOAD, "symbol": "NVDA"})
    assert _widgets(card, ui.input)[0].value == "NVDA"


def test_the_symbol_box_starts_on_spy_with_an_empty_cache():
    from nicegui import ui
    card = _render_page()
    assert _widgets(card, ui.input)[0].value == "SPY"


def test_tabbing_out_of_the_seeded_box_does_not_rescan(monkeypatch):
    """The dedup is seeded from the box's value at bind time, so the box must
    already hold the cached symbol by then - otherwise the first tab-out reads
    NVDA != SPY and fires a scan nobody asked for."""
    from nicegui import ui
    from nicegui.events import GenericEventArguments
    card = _render_page({**_PAYLOAD, "symbol": "NVDA"})
    sent = []
    monkeypatch.setattr(bus_client, "request", lambda *a, **k: sent.append(a))
    symbol = _widgets(card, ui.input)[0]
    (listener,) = [l for l in symbol._event_listeners.values()
                   if l.type == "focusout"]
    with symbol.parent_slot:
        listener.handler(GenericEventArguments(sender=symbol, client=symbol.client,
                                               args=None))
    assert sent == []


def _cached_scan(**params):
    base = {"symbol": "NVDA", "dte_min": 7, "dte_max": 14,
            "put_d_min": -0.30, "put_d_max": -0.20,
            "call_d_min": 0.20, "call_d_max": 0.30, "min_cr_fraction": 0.15}
    return {**_PAYLOAD, "symbol": "NVDA", "params": {**base, **params}}


def test_the_scan_bar_starts_on_the_cached_scan_s_params():
    card = _render_page(_cached_scan())
    assert (_number(card, "DTE min").value, _number(card, "DTE max").value) == (7, 14)
    assert _segment(card, _EXPIRY)[1] == "1–2 wk"
    assert _segment(card, _RISK)[1] == "Aggressive"
    assert _number(card, "Put Δ min").value == -0.30
    assert _number(card, "Call Δ max").value == 0.30
    assert _number(card, "Min credit %").value == 15.0


def test_a_cached_hand_edited_scan_shows_custom_and_no_preset():
    from nicegui import ui
    card = _render_page(_cached_scan(dte_min=3, dte_max=21, put_d_min=-0.27))
    assert _segment(card, _EXPIRY)[1] is None
    assert _segment(card, _RISK)[1] is None
    (custom,) = [e for e in _widgets(card, ui.label) if e.text == swing.fv.RISK_CUSTOM]
    assert custom.visible


def test_the_scan_bar_starts_on_defaults_with_an_empty_cache():
    from nicegui import ui
    card = _render_page()
    assert (_number(card, "DTE min").value, _number(card, "DTE max").value) == (0, None)
    assert _segment(card, _EXPIRY)[1] == "All"
    assert _segment(card, _RISK)[1] == swing.fv.RISK_DEFAULT
    (custom,) = [e for e in _widgets(card, ui.label) if e.text == swing.fv.RISK_CUSTOM]
    assert not custom.visible


def test_scanning_again_from_a_seeded_bar_resends_the_cached_params(monkeypatch):
    card = _render_page(_cached_scan())
    sent = []
    monkeypatch.setattr(bus_client, "request", lambda *a, **k: sent.append(a))
    _click(_buttons(card)["Scan"], card)
    args = sent[0][1]["args"]
    assert args == {"symbol": "NVDA", "dte_min": 7, "dte_max": 14,
                    "put_d_min": -0.30, "put_d_max": -0.20,
                    "call_d_min": 0.20, "call_d_max": 0.30, "min_cr_fraction": 0.15}


# ------------------------------------------------- whole chain: no DTE limit
# (docs/plans/2026-09-14-strategy-finder-whole-chain-design.md)

_BANDS = {"put_d_min": -0.2, "put_d_max": -0.1, "call_d_min": 0.1, "call_d_max": 0.2}


def test_scan_params_blank_dte_max_is_no_limit():
    assert swing.scan_params("spy", 0, None, _BANDS, 10)["dte_max"] is None
    assert swing.scan_params("spy", 0, "", _BANDS, 10)["dte_max"] is None
    assert swing.scan_params("spy", 0, 60.0, _BANDS, 10)["dte_max"] == 60
    assert isinstance(swing.scan_params("spy", 0, 60.0, _BANDS, 10)["dte_max"], int)


def test_the_expiry_group_has_six_pills_and_all_is_the_default():
    card = _render_page()
    buttons, active = _segment(card, _EXPIRY)
    assert list(buttons) == ["1–2 wk", "2–6 wk", "1–3 mo", "3–12 mo", "1 yr+", "All"]
    assert active == "All"


def test_the_dte_max_box_says_no_limit_when_blank():
    card = _render_page()
    box = _number(card, "DTE max")
    assert box.value is None
    assert box.props.get("placeholder") == "no limit"


def test_all_then_scan_sends_no_upper_limit_and_a_typed_max_is_sent(monkeypatch):
    card = _render_page(_cached_scan())
    sent = []
    monkeypatch.setattr(bus_client, "request", lambda d, cmd: sent.append(cmd["args"]))
    _click(_buttons(card)["All"], card)
    assert (_number(card, "DTE min").value, _number(card, "DTE max").value) == (0, None)
    _click(_buttons(card)["Scan"], card)
    assert sent[-1]["dte_min"] == 0 and sent[-1]["dte_max"] is None
    _number(card, "DTE max").value = 60
    assert _segment(card, _EXPIRY)[1] is None
    _click(_buttons(card)["Scan"], card)
    assert sent[-1]["dte_max"] == 60


# --------------------------------------------------------- the earnings tag

# The report is in the CURRENT year: the tag adds ", <year>" for any other year
# (finder_view.earnings_text), so a fixed 2026-11-19 reads "Earnings Nov 19, 2026"
# from 1 January 2027. The year suffix has its own test beside the builder.
_EARN = {**_FLY, "id": "earn", "spans_earnings": True,
         "earnings_date": f"{dt.date.today().year}-11-19"}


def test_a_stamped_card_carries_the_earnings_badge_and_an_unstamped_one_does_not():
    from nicegui import ui
    card = _render_page({**_PAYLOAD, "signals": [_EARN, _NAKED]})
    (grid,) = [e for e in card.descendants() if "grid" in e._classes]
    tags = [e for e in grid.descendants()
            if isinstance(e, ui.label) and e.text.startswith("Earnings")]
    assert [t.text for t in tags] == ["Earnings Nov 19"]
    assert set(swing.BADGE_WARN.split()) <= set(tags[0]._classes)


def test_a_stamped_row_carries_the_earnings_text_and_an_unstamped_one_does_not():
    rows = {r["id"]: r for r in swing.finder_rows([_EARN, _NAKED])}
    assert rows["earn"]["earnings"] == "Earnings Nov 19"
    assert rows["sp"]["earnings"] is None


def test_the_strategy_slot_shows_the_earnings_tag_as_text_never_html():
    slot = swing._STRATEGY_SLOT
    assert 'v-if="props.row.earnings"' in slot
    assert "{{ props.row.earnings }}" in slot
    assert 'v-html="props.row.earnings"' not in slot
    # The warn colour is the shared badge token, as classes.
    assert swing.BADGE_WARN in slot


# ------------------------------------------- the spinner holds until the answer

def test_scan_timeout_is_three_minutes():
    assert swing.SCAN_TIMEOUT_SEC == 180


def test_scanning_text_is_the_counter_s_own_head():
    for sym in ("spy", "", 'a"b c', None):
        assert swing.scanning_text(sym) == swing.fv.scan_timeout_text(sym, None)


def _scan_busy(card):
    """The list's spinner scrim and its 1 s watchdog timer."""
    from nicegui import ui
    (spinner,) = [e for e in card.descendants() if isinstance(e, ui.spinner)]
    scrim = spinner.parent_slot.parent
    from pages import busy
    # build_busy mounts its watchdog outside the target, beside the page's own
    # timers; it carries busy's marker.
    (watchdog,) = [t for t in card.descendants()
                   if isinstance(t, ui.timer) and busy.WATCHDOG_MARK in t._markers]
    return scrim, watchdog


def _tick_after(card, monkeypatch, seconds):
    from pages import busy
    scrim, watchdog = _scan_busy(card)
    start = busy._time.monotonic()
    monkeypatch.setattr(busy._time, "monotonic", lambda: start + seconds)
    with card:
        watchdog.callback()
    return scrim


def test_the_spinner_outlasts_the_old_thirty_second_backstop(monkeypatch):
    from nicegui import ui
    card = _render_page(_PAYLOAD)
    _scan(card, monkeypatch, "msft")
    scrim = _tick_after(card, monkeypatch, 31)
    assert scrim.visible
    assert _placeholder_texts(card) == ["Scanning MSFT…"] * 4
    (count,) = [e for e in scrim.descendants() if isinstance(e, ui.label)]
    assert count.text == "Scanning MSFT… 31 s"
    one_shots = [t for t in card.descendants()
                 if isinstance(t, ui.timer) and t.interval == swing.SCAN_TIMEOUT_SEC]
    assert len(one_shots) == 1


def test_the_counter_names_the_current_request_s_symbol(monkeypatch):
    from nicegui import ui
    card = _render_page(_PAYLOAD)
    _scan(card, monkeypatch, "aapl")
    _scan(card, monkeypatch, "msft")
    scrim = _tick_after(card, monkeypatch, 5)
    (count,) = [e for e in scrim.descendants() if isinstance(e, ui.label)]
    assert count.text == "Scanning MSFT… 5 s"


def test_an_answering_payload_hides_the_spinner(monkeypatch):
    from nicegui import ui
    card = _render_page(_PAYLOAD)
    (table,) = _widgets(card, ui.table)
    _scan(card, monkeypatch, "msft")
    scrim = _tick_after(card, monkeypatch, 31)
    _publish({**_PAYLOAD, "symbol": "AAPL"})          # not ours
    _fire_poll(card)
    assert scrim.visible and table.rows == []
    _publish({**_PAYLOAD, "symbol": "MSFT"})
    _fire_poll(card)
    assert not scrim.visible
    assert {r["id"] for r in table.rows} == {"fly", "sp"}


def test_a_failed_scan_answer_ends_the_wait_and_says_so(monkeypatch):
    from nicegui import ui
    card = _render_page(_PAYLOAD)
    (table,) = _widgets(card, ui.table)
    _scan(card, monkeypatch, "msft")
    scrim, _ = _scan_busy(card)
    assert scrim.visible
    _publish({"symbol": "MSFT", "signals": [], "error": "TypeError", "spot": 410.5})
    _fire_poll(card)
    assert not scrim.visible
    assert table.rows == []
    assert table.props["no-data-label"] == (
        "The scan for MSFT failed. Check System Status and scan again.")
    assert _placeholder_texts(card) == []
    (failed,) = [e for e in _widgets(card, ui.label) if e.text == "Scan failed"]
    assert failed.parent_slot.parent.visible


def test_a_zero_idea_answer_shows_the_price_in_the_summary(monkeypatch):
    from nicegui import ui
    card = _render_page(_PAYLOAD)
    _scan(card, monkeypatch, "spy")
    _publish({"symbol": "SPY", "signals": [], "spot": 764.48, "filtered_out": 18,
              "vol_filtered": 0})
    _fire_poll(card)
    (price,) = [e for e in _widgets(card, ui.label) if e.text == "$764.48"]
    summary = price.parent_slot.parent
    assert summary.visible
    texts = [e.text for e in summary.descendants() if isinstance(e, ui.label)]
    assert "0 ideas · 18 below the quality bar" in texts
    (table,) = _widgets(card, ui.table)
    assert table.props["no-data-label"] == (
        "No strategies cleared the quality bar for SPY at $764.48.")


def test_a_payload_with_no_price_says_price_unavailable():
    from nicegui import ui
    card = _render_page({"symbol": "SPY", "signals": [], "filtered_out": 1})
    assert [e for e in _widgets(card, ui.label) if e.text == "Price unavailable"]


# ---------------------------------------------------------------- paged list

def _many(n):
    return [{**_FLY, "id": f"s{i:03d}", "composite_score": 50.0 + (i % 40),
             "max_loss": float(i), "group": "BUTTERFLY" if i % 2 else "VERTICAL"}
            for i in range(n)]


_COLS = swing.fv.finder_columns()


def test_page_of_slices_fifty_and_reports_the_total():
    rows = [{"id": i, "_max_loss_n": i} for i in range(120)]
    page, pag = swing.page_of(rows, _COLS, None)
    assert [r["id"] for r in page] == list(range(50))
    assert pag == {"sortBy": None, "descending": False, "page": 1,
                   "rowsPerPage": swing.PAGE_SIZE, "rowsNumber": 120}
    page, pag = swing.page_of(rows, _COLS, {"page": 3, "rowsPerPage": 50})
    assert [r["id"] for r in page] == list(range(100, 120)) and pag["page"] == 3


def test_page_of_sorts_the_whole_list_before_slicing():
    rows = [{"id": i, "_max_loss_n": (i * 37) % 120} for i in range(120)]
    req = {"sortBy": "max_loss", "descending": True, "page": 1, "rowsPerPage": 50}
    page, pag = swing.page_of(rows, _COLS, req)
    assert [r["_max_loss_n"] for r in page] == list(range(119, 69, -1))
    assert (pag["sortBy"], pag["descending"]) == ("max_loss", True)
    page, _ = swing.page_of(rows, _COLS, {**req, "descending": False, "page": 2})
    assert [r["_max_loss_n"] for r in page] == list(range(50, 100))


def test_page_of_sorts_like_quasar_missing_first_ascending():
    rows = [{"id": "a", "_pop_n": 40.0}, {"id": "b", "_pop_n": None},
            {"id": "c", "_pop_n": 10.0}]
    up, _ = swing.page_of(rows, _COLS, {"sortBy": "pop", "descending": False})
    down, _ = swing.page_of(rows, _COLS, {"sortBy": "pop", "descending": True})
    assert [r["id"] for r in up] == ["b", "c", "a"]
    assert [r["id"] for r in down] == ["a", "c", "b"]
    text, _ = swing.page_of([{"id": 1, "strategy": "b"}, {"id": 2, "strategy": "A"}],
                            _COLS, {"sortBy": "strategy", "descending": False})
    assert [r["id"] for r in text] == [2, 1]


def test_page_of_clamps_a_page_past_the_end_and_ignores_an_unknown_column():
    rows = [{"id": i} for i in range(60)]
    page, pag = swing.page_of(rows, _COLS, {"page": 9, "sortBy": "nope",
                                            "rowsPerPage": 0})
    assert pag["page"] == 2 and pag["rowsPerPage"] == swing.PAGE_SIZE
    assert pag["sortBy"] is None
    assert [r["id"] for r in page] == list(range(50, 60))
    empty, pag = swing.page_of([], _COLS, {"page": 4})
    assert empty == [] and pag["page"] == 1 and pag["rowsNumber"] == 0


def _request_page(card, pagination):
    from nicegui import ui
    from nicegui.events import GenericEventArguments
    (table,) = _widgets(card, ui.table)
    (listener,) = [l for l in table._event_listeners.values() if l.type == "request"]
    with card:
        listener.handler(GenericEventArguments(sender=table, client=table.client,
                                               args={"pagination": pagination}))


def test_the_list_sends_one_page_at_a_time():
    from nicegui import ui
    card = _render_page({**_PAYLOAD, "signals": _many(120)})
    (table,) = _widgets(card, ui.table)
    assert len(table.rows) == 50
    assert table.pagination["rowsPerPage"] == 50
    assert table.pagination["rowsNumber"] == 120 and table.pagination["page"] == 1
    assert table.props["rows-per-page-options"] == [50]
    _request_page(card, {"sortBy": "max_loss", "descending": True, "page": 2,
                         "rowsPerPage": 50})
    assert [r["id"] for r in table.rows][:2] == ["s069", "s068"]
    assert table.pagination["page"] == 2 and table.pagination["sortBy"] == "max_loss"


def test_a_chip_click_returns_the_list_to_page_one():
    from nicegui import ui
    card = _render_page({**_PAYLOAD, "signals": _many(120)})
    (table,) = _widgets(card, ui.table)
    _request_page(card, {"sortBy": "max_loss", "descending": True, "page": 2,
                         "rowsPerPage": 50})
    _click(_buttons(card)["Spreads 60"], card)
    assert table.pagination["page"] == 1 and table.pagination["rowsNumber"] == 60
    # The sort the reader chose survives the filter.
    assert table.rows[0]["id"] == "s118"


def test_a_new_scan_returns_the_list_to_page_one(monkeypatch):
    from nicegui import ui
    card = _render_page({**_PAYLOAD, "signals": _many(120)})
    (table,) = _widgets(card, ui.table)
    _request_page(card, {"sortBy": None, "descending": False, "page": 3,
                         "rowsPerPage": 50})
    assert table.pagination["page"] == 3
    _scan(card, monkeypatch, "spy")
    assert table.pagination["page"] == 1 and table.rows == []
    _publish({**_PAYLOAD, "signals": _many(120)})
    _fire_poll(card)
    assert table.pagination["page"] == 1 and len(table.rows) == 50


def test_a_row_click_on_a_later_page_selects_its_signal():
    card = _render_page({**_PAYLOAD, "signals": _many(120)})
    _request_page(card, {"sortBy": None, "descending": False, "page": 3,
                         "rowsPerPage": 50})
    _row_click(card, "s119")
    assert "w-[360px]" in _panel(card)._classes


def test_the_page_request_asks_the_browser_for_the_pagination_only():
    """The wire shape: Quasar's ``request`` also carries a ``getCellValue``
    function, so the listener names the one field it reads. Dropping the args
    list would change what the browser sends."""
    from nicegui import ui
    card = _render_page({**_PAYLOAD, "signals": _many(120)})
    (table,) = _widgets(card, ui.table)
    (listener,) = [l for l in table._event_listeners.values() if l.type == "request"]
    assert listener.args == [["pagination"]]


# ------------------------------------------------------------ review fixes

def test_scan_params_blank_dte_min_is_zero():
    assert swing.scan_params("spy", None, 30, _BANDS, 10)["dte_min"] == 0
    assert swing.scan_params("spy", " ", 30, _BANDS, 10)["dte_min"] == 0
    assert swing.scan_params("spy", 7.0, 30, _BANDS, 10)["dte_min"] == 7


def test_a_blank_dte_min_box_still_scans_from_today(monkeypatch):
    card = _render_page()
    sent = []
    monkeypatch.setattr(bus_client, "request", lambda d, cmd: sent.append(cmd["args"]))
    _number(card, "DTE min").value = None
    _click(_buttons(card)["Scan"], card)
    assert sent and sent[-1]["dte_min"] == 0 and sent[-1]["dte_max"] is None


def _count_updates(monkeypatch, table):
    calls = []
    real = table.update
    monkeypatch.setattr(table, "update", lambda: (calls.append(1), real())[1])
    return calls


def test_a_chip_repaint_pushes_the_table_once(monkeypatch):
    from nicegui import ui
    card = _render_page({**_PAYLOAD, "signals": _many(120)})
    (table,) = _widgets(card, ui.table)
    calls = _count_updates(monkeypatch, table)
    _click(_buttons(card)["Spreads 60"], card)
    assert len(calls) == 1


def test_an_answer_and_a_scan_each_push_the_table_once(monkeypatch):
    from nicegui import ui
    card = _render_page(_PAYLOAD)
    (table,) = _widgets(card, ui.table)
    calls = _count_updates(monkeypatch, table)
    _scan(card, monkeypatch, "msft")
    assert len(calls) == 1
    calls.clear()
    _publish({**_PAYLOAD, "symbol": "MSFT", "signals": _many(120)})
    _fire_poll(card)
    assert len(calls) == 1 and len(table.rows) == 50
    calls.clear()
    _request_page(card, {"sortBy": None, "descending": False, "page": 2,
                         "rowsPerPage": 50})
    assert len(calls) == 1


def test_payoff_shapes_are_built_only_for_the_page_sent(monkeypatch):
    from nicegui import ui
    built = []
    real = swing.fv.payoff_svg

    def spy(curve, spot, width=120, height=32):
        if curve and width == 72:            # a list-row shape with a curve to draw
            built.append(1)
        return real(curve, spot, width=width, height=height)

    monkeypatch.setattr(swing.fv, "payoff_svg", spy)
    card = _render_page({**_PAYLOAD, "signals": _many(120)})
    (table,) = _widgets(card, ui.table)
    assert len(built) == 50
    assert all(r["_payoff_svg"].startswith("<svg") for r in table.rows)
    built.clear()
    _request_page(card, {"sortBy": "max_loss", "descending": True, "page": 3,
                         "rowsPerPage": 50})
    assert len(built) == 20 and len(table.rows) == 20
    assert all(r["_payoff_svg"].startswith("<svg") for r in table.rows)


def test_list_rows_are_shapeless_and_paired_with_their_signals():
    sigs = _many(5)
    rows, paired = swing.list_rows(sigs)
    assert [r["id"] for r in rows] == [s["id"] for s in paired]
    assert all(r["_payoff_svg"] == "" for r in rows)
    shaped = swing.with_shapes(rows[:2], lambda r: {s["id"]: s for s in paired}[r["id"]])
    assert [r["_payoff_svg"] for r in shaped] == [
        swing.finder_rows([s])[0]["_payoff_svg"] for s in paired[:2]]
    assert rows[0]["_payoff_svg"] == ""          # the stored row is not mutated


def test_the_scan_timeout_not_the_spinner_ends_the_wait(monkeypatch):
    """The spinner's own deadline sits past SCAN_TIMEOUT_SEC, so the timed-out
    handler - which also says what happened - is the one thing that ends it."""
    card = _render_page(_PAYLOAD)
    _scan(card, monkeypatch, "msft")
    scrim = _tick_after(card, monkeypatch, swing.SCAN_TIMEOUT_SEC + 1)
    assert scrim.visible
    _fire_scan_timeout(card)
    assert not scrim.visible
    assert _placeholder_texts(card) == ["No result for MSFT yet."]


# ------------------------------------------------- one scan per request
# Typing a symbol then clicking Scan fires the box's focusout scan AND the
# button's: two identical whole-chain scans queued on a serial consumer.

def _focusout(card):
    from nicegui import ui
    from nicegui.events import GenericEventArguments
    symbol = _widgets(card, ui.input)[0]
    (listener,) = [l for l in symbol._event_listeners.values() if l.type == "focusout"]
    with symbol.parent_slot:
        listener.handler(GenericEventArguments(sender=symbol, client=symbol.client,
                                               args=None))


def _recording(monkeypatch):
    sent = []
    monkeypatch.setattr(bus_client, "request", lambda d, cmd: sent.append(cmd["args"]))
    return sent


def _scan_timers(card):
    from nicegui import ui
    return [t for t in card.descendants()
            if isinstance(t, ui.timer) and t.interval == swing.SCAN_TIMEOUT_SEC]


def test_focusout_then_scan_with_the_same_params_sends_one_scan(monkeypatch):
    from nicegui import ui
    card = _render_page(_PAYLOAD)
    sent = _recording(monkeypatch)
    _widgets(card, ui.input)[0].value = "qqq"
    _focusout(card)
    _click(_buttons(card)["Scan"], card)
    assert len(sent) == 1 and sent[0]["symbol"] == "QQQ"
    assert len(_scan_timers(card)) == 1          # no second timer armed
    assert _placeholder_texts(card) == ["Scanning QQQ…"] * 4


def test_a_changed_request_while_one_is_in_flight_still_scans(monkeypatch):
    from nicegui import ui
    card = _render_page(_PAYLOAD)
    sent = _recording(monkeypatch)
    _widgets(card, ui.input)[0].value = "qqq"
    _focusout(card)
    _click(_buttons(card)["1–2 wk"], card)
    _click(_buttons(card)["Scan"], card)
    assert len(sent) == 2
    assert (sent[0]["dte_min"], sent[1]["dte_min"]) == (0, 7)


def test_the_same_request_after_its_answer_landed_scans_again(monkeypatch):
    card = _render_page(_PAYLOAD)
    sent = _recording(monkeypatch)
    _click(_buttons(card)["Scan"], card)
    _publish({**_PAYLOAD, "params": sent[0]})
    _fire_poll(card)
    _click(_buttons(card)["Scan"], card)
    assert len(sent) == 2 and sent[0] == sent[1]


def test_the_same_request_after_the_scan_timed_out_may_be_sent_again(monkeypatch):
    card = _render_page(_PAYLOAD)
    sent = _recording(monkeypatch)
    _click(_buttons(card)["Scan"], card)
    _click(_buttons(card)["Scan"], card)
    assert len(sent) == 1
    _fire_scan_timeout(card)
    _click(_buttons(card)["Scan"], card)
    assert len(sent) == 2 and sent[0] == sent[1]
    assert _placeholder_texts(card) == ["Scanning SPY…"] * 4


# ------------------------------------------------ the large-chain chooser
# (docs/plans/2026-09-14-strategy-finder-large-chain-chooser-design.md §2-3)

_CHOICES = [
    {"key": "next_30", "label": "Next 30 days", "count": 23, "est_seconds": 17},
    {"key": "next_90", "label": "Next 90 days", "count": 35, "est_seconds": 26},
    {"key": "monthly", "label": "Monthlies only", "count": 0, "est_seconds": 0},
    {"key": "all", "label": "Everything", "count": 56, "est_seconds": 42},
]
_ASK_PARAMS = {"symbol": "$SPX", "dte_min": 0, "dte_max": None,
               "put_d_min": -0.25, "put_d_max": -0.15,
               "call_d_min": 0.15, "call_d_max": 0.25, "min_cr_fraction": 0.10}
_ASK = {"symbol": "$SPX", "spot": 6512.25, "signals": [], "needs_choice": True,
        "expiration_count": 56, "choices": _CHOICES, "expiry_choice": None,
        "params": _ASK_PARAMS}
_NEXT_90 = "Next 90 days · 35 · ~26 s"
_ALL_CHAIN = "Everything · 56 · ~42 s"


def _chosen(params, **kw):
    """The answer to a scan that applied ``params['expiry_choice']``."""
    return {"symbol": params["symbol"], "spot": 6512.25, "signals": [_FLY, _NAKED],
            "needs_choice": False, "expiration_count": 56, "expirations_scanned": 35,
            "choices": _CHOICES, "expiry_choice": params.get("expiry_choice"),
            "params": params, **kw}


def _grid(card):
    (grid,) = [e for e in card.descendants() if "grid" in e._classes]
    return grid


def _chooser_buttons(card):
    from nicegui import ui
    return {b.text: b for b in _grid(card).descendants() if isinstance(b, ui.button)}


def _summary_labels(card):
    from nicegui import ui
    (price,) = [e for e in _widgets(card, ui.label) if e.text == "$6,512.25"]
    return [e.text for e in price.parent_slot.parent.descendants()
            if isinstance(e, ui.label)]


def _change_buttons(card):
    from nicegui import ui
    return [b for b in _widgets(card, ui.button) if getattr(b, "text", "") == "Change"]


def test_scan_params_carry_expiry_choice_only_when_one_is_given():
    base = swing.scan_params("spy", 0, None, _BANDS, 10)
    assert "expiry_choice" not in base
    assert "expiry_choice" not in swing.scan_params("spy", 0, None, _BANDS, 10,
                                                    expiry_choice=None)
    chosen = swing.scan_params("spy", 0, None, _BANDS, 10, expiry_choice="monthly")
    assert chosen == {**base, "expiry_choice": "monthly"}


# The stale guard's own expiry_choice tolerance is pinned in test_finder_view.py.


def test_a_chooser_answer_draws_one_card_of_four_buttons():
    from nicegui import ui
    card = _render_page(_ASK)
    (only,) = list(_grid(card).default_slot.children)
    assert "col-span-full" in only._classes
    assert set(swing.CARD.split()) <= set(only._classes)
    texts = [e.text for e in only.descendants() if isinstance(e, ui.label)]
    assert texts == ["$SPX lists 56 expirations in this range.", "Choose what to scan:"]
    buttons = _chooser_buttons(card)
    assert list(buttons) == ["Next 30 days · 23 · ~17 s", _NEXT_90,
                             "Monthlies only · 0", _ALL_CHAIN]
    for text, b in buttons.items():
        # theme.BTN, not swing.BTN: the page stopped importing the token when
        # the picks became kit.button(kind="secondary") - same value, one owner.
        from pages.options import theme
        assert set(theme.BTN.split()) <= set(b._classes) and "no-caps" in b.props
        assert ("disable" in b.props) is (text == "Monthlies only · 0"), text
    assert not [e for e in only.descendants() if "animate-pulse" in e._classes]
    # No chips, an empty list that names the choice, and a summary that asks.
    (table,) = _widgets(card, ui.table)
    assert table.rows == [] and table.visible
    assert table.props["no-data-label"] == "Choose which expirations to scan for $SPX."
    assert not [t for t in _buttons(card) if t.startswith("All ")]
    assert "56 expirations — choose what to scan" in _summary_labels(card)
    assert _change_buttons(card) == []


def test_a_pick_scans_with_that_choice_and_waits_like_any_scan(monkeypatch):
    card = _render_page(_ASK)
    sent = _recording(monkeypatch)
    _click(_chooser_buttons(card)[_NEXT_90], card)
    assert sent == [{**_ASK_PARAMS, "expiry_choice": "next_90"}]
    assert _placeholder_texts(card) == ["Scanning $SPX…"] * 4
    scrim, _ = _scan_busy(card)
    assert scrim.visible
    # The timeout outlives the chooser card it was clicked from.
    assert len(_scan_timers(card)) == 1
    _fire_scan_timeout(card)
    assert not scrim.visible
    assert _placeholder_texts(card) == ["No result for $SPX yet."]


def test_a_chosen_scan_lands_with_the_scanned_line_and_change(monkeypatch):
    from nicegui import ui
    card = _render_page(_ASK)
    sent = _recording(monkeypatch)
    _click(_chooser_buttons(card)[_NEXT_90], card)
    _publish(_chosen(sent[-1]))
    _fire_poll(card)
    (table,) = _widgets(card, ui.table)
    assert {r["id"] for r in table.rows} == {"fly", "sp"}
    assert "2 ideas · Scanned 35 of 56 expirations · Next 90 days" in _summary_labels(card)
    (change,) = _change_buttons(card)
    # ⚠ Was `"flat" in change.props`: the page's own CHANGE_LINK (a flat,
    # focus-blue, underline-on-hover link) retired on 2026-09-20 for the kit's
    # QUIET kind, whose own docstring names "Change" as the control it is for.
    assert "no-caps" in change.props
    from pages.options import theme
    assert set(theme.BTN_QUIET.split()) <= set(change._classes)


def test_the_pick_is_remembered_for_that_symbol_and_not_for_another(monkeypatch):
    from nicegui import ui
    card = _render_page(_ASK)
    sent = _recording(monkeypatch)
    _click(_chooser_buttons(card)[_NEXT_90], card)
    _publish(_chosen(sent[-1]))
    _fire_poll(card)
    box = _widgets(card, ui.input)[0]
    box.value = "$spx"                               # typed lower-case
    _click(_buttons(card)["Scan"], card)
    assert sent[-1] == {**_ASK_PARAMS, "expiry_choice": "next_90"}
    _publish(_chosen(sent[-1]))
    _fire_poll(card)
    box.value = "qqq"
    _click(_buttons(card)["Scan"], card)
    assert sent[-1]["symbol"] == "QQQ" and "expiry_choice" not in sent[-1]


def test_a_fresh_page_remembers_no_pick(monkeypatch):
    card = _render_page(_ASK)
    sent = _recording(monkeypatch)
    _click(_chooser_buttons(card)[_NEXT_90], card)
    assert sent[-1]["expiry_choice"] == "next_90"
    card = _render_page(_ASK)
    _click(_buttons(card)["Scan"], card)
    assert sent[-1] == _ASK_PARAMS


def test_a_pick_scans_the_chooser_s_symbol_even_if_the_box_moved_on(monkeypatch):
    from nicegui import ui
    card = _render_page(_ASK)
    sent = _recording(monkeypatch)
    box = _widgets(card, ui.input)[0]
    box.value = "msft"
    _click(_chooser_buttons(card)[_NEXT_90], card)
    assert sent[-1] == {**_ASK_PARAMS, "expiry_choice": "next_90"}
    assert box.value == "$SPX"


def test_change_reopens_the_chooser_without_a_scan_and_a_pick_scans(monkeypatch):
    card = _render_page(_chosen({**_ASK_PARAMS, "expiry_choice": "next_90"}))
    sent = _recording(monkeypatch)
    (change,) = _change_buttons(card)
    _click(change, card)
    assert sent == []
    assert list(_chooser_buttons(card)) == ["Next 30 days · 23 · ~17 s", _NEXT_90,
                                            "Monthlies only · 0", _ALL_CHAIN]
    _click(_chooser_buttons(card)[_ALL_CHAIN], card)
    assert sent == [{**_ASK_PARAMS, "expiry_choice": "all"}]


def test_no_change_control_without_choices_to_offer():
    for bad in (None, [], [{"key": "weekly", "count": 3}]):
        card = _render_page(_chosen({**_ASK_PARAMS, "expiry_choice": "next_90"},
                                    choices=bad))
        assert _change_buttons(card) == [], bad


def test_a_chooser_answer_for_another_symbol_never_lands_under_a_scan(monkeypatch):
    from nicegui import ui
    card = _render_page(_PAYLOAD)
    (table,) = _widgets(card, ui.table)
    _scan(card, monkeypatch, "msft")
    _publish(_ASK)
    _fire_poll(card)
    assert _placeholder_texts(card) == ["Scanning MSFT…"] * 4
    assert table.props["no-data-label"] == "Scanning MSFT…"


def test_a_pick_while_a_scan_without_one_is_in_flight_still_sends(monkeypatch):
    from nicegui.events import GenericEventArguments
    card = _render_page(_ASK)
    sent = _recording(monkeypatch)
    pick = _chooser_buttons(card)[_NEXT_90]
    (listener,) = [l for l in pick._event_listeners.values()
                   if l.type.split(".")[0] == "click"]
    _click(_buttons(card)["Scan"], card)            # $SPX, no choice, in flight
    with card:
        listener.handler(GenericEventArguments(sender=pick, client=card.client, args=None))
    assert sent == [_ASK_PARAMS, {**_ASK_PARAMS, "expiry_choice": "next_90"}]
    # ...and the same chosen request again, still in flight, is one scan.
    _click(_buttons(card)["Scan"], card)
    assert len(sent) == 2


def test_the_dte_boxes_fit_the_no_limit_placeholder_and_align():
    card = _render_page()
    for label in ("DTE min", "DTE max"):
        classes = _number(card, label)._classes
        assert "w-24" in classes and "w-20" not in classes, label


def test_answers_request_needs_the_same_expiry_choice_when_params_are_echoed():
    plain = dict(_ASK_PARAMS)
    pick = {**_ASK_PARAMS, "expiry_choice": "next_90"}
    assert swing.answers_request(pick, _chosen(pick))
    assert swing.answers_request(plain, _ASK)
    assert not swing.answers_request(pick, _ASK)                 # the ask, not the pick
    assert not swing.answers_request(plain, _chosen(pick))       # the pick, not the ask
    # Everything the shared guard already refuses stays refused.
    assert not swing.answers_request(pick, {**_chosen(pick), "symbol": "SPY"})
    # No echo to compare, or nothing waiting: the old behaviour.
    assert swing.answers_request(pick, {"symbol": "$SPX", "signals": []})
    assert swing.answers_request(None, _ASK)


def test_the_ask_that_preceded_a_pick_never_ends_the_pick_s_wait(monkeypatch):
    from nicegui import ui
    card = _render_page(_ASK)
    sent = _recording(monkeypatch)
    pick = _chooser_buttons(card)[_NEXT_90]
    (listener,) = [l for l in pick._event_listeners.values()
                   if l.type.split(".")[0] == "click"]
    from nicegui.events import GenericEventArguments
    _click(_buttons(card)["Scan"], card)            # a plain $SPX scan in flight
    with card:
        listener.handler(GenericEventArguments(sender=pick, client=card.client, args=None))
    _publish({**_ASK, "params": sent[0]})           # the plain scan's answer: it asks
    _fire_poll(card)
    assert _placeholder_texts(card) == ["Scanning $SPX…"] * 4
    _publish(_chosen(sent[1]))
    _fire_poll(card)
    (table,) = _widgets(card, ui.table)
    assert {r["id"] for r in table.rows} == {"fly", "sp"}


def test_change_carries_an_accessible_name_and_a_keyboard_focus_mark():
    """⚠ The MARK changed on 2026-09-20 and this assertion follows it.
    Change was a bare link carrying its own ``focus-visible:underline``; it is
    now the kit's QUIET button, so its keyboard mark is Quasar's own
    ``q-focus-helper`` - the same one every other button in the app shows. What
    has to stay true is that this page does not take that helper away: the one
    rule in FINDER_CSS that switches it off is scoped to the Advanced
    expansion's header, where a full-width grey slab was the problem."""
    from nicegui import ui
    card = _render_page(_chosen({**_ASK_PARAMS, "expiry_choice": "next_90"}))
    (change,) = _change_buttons(card)
    assert change.props.get("aria-label") == "Change which expirations to scan"
    assert isinstance(change, ui.button)          # a QBtn, so it has the helper
    for rule in swing.FINDER_CSS.splitlines():
        if "q-focus-helper" in rule:
            assert rule.startswith(".finder-advanced ")
    assert "finder-advanced" not in change._classes


def test_an_empty_pick_says_so_and_offers_change(monkeypatch):
    from nicegui import ui
    card = _render_page(_ASK)
    sent = _recording(monkeypatch)
    _click(_chooser_buttons(card)["Next 30 days · 23 · ~17 s"], card)
    _publish({**_chosen(sent[-1]), "signals": [], "no_expiries_in_range": True,
              "expirations_scanned": 0, "expiries_failed": 0})
    _fire_poll(card)
    (table,) = _widgets(card, ui.table)
    assert table.props["no-data-label"] == (
        "Next 30 days holds no expirations in this range for $SPX — "
        "use Change to pick another.")
    assert "0 ideas · Scanned 0 of 56 expirations · Next 30 days" in _summary_labels(card)
    assert len(_change_buttons(card)) == 1


def test_a_remembered_pick_on_a_small_range_paints_and_ends_the_wait(monkeypatch):
    """A range of 30 or fewer expirations ignores the choice: the echo still
    carries the request's expiry_choice, the answer's own is null."""
    from nicegui import ui
    card = _render_page(_ASK)
    sent = _recording(monkeypatch)
    _click(_chooser_buttons(card)[_NEXT_90], card)
    scrim, _ = _scan_busy(card)
    assert scrim.visible
    _publish({"symbol": "$SPX", "spot": 6512.25, "signals": [_FLY],
              "needs_choice": False, "expiration_count": 12, "expirations_scanned": None,
              "choices": None, "expiry_choice": None, "params": sent[-1]})
    _fire_poll(card)
    assert not scrim.visible
    (table,) = _widgets(card, ui.table)
    assert [r["id"] for r in table.rows] == ["fly"]
    assert "1 idea" in _summary_labels(card)
    assert _change_buttons(card) == []


def test_tabbing_out_after_a_pick_sends_no_second_scan(monkeypatch):
    card = _render_page(_PAYLOAD)                    # the box, and its dedupe, on SPY
    sent = _recording(monkeypatch)
    _publish(_ASK)                                   # nothing waiting: the ask paints
    _fire_poll(card)
    _click(_chooser_buttons(card)[_NEXT_90], card)
    assert len(sent) == 1
    _publish(_chosen(sent[-1]))
    _fire_poll(card)
    _focusout(card)                                  # the box now reads $SPX
    assert len(sent) == 1


def test_tabbing_out_after_a_handoff_sends_no_second_scan(monkeypatch):
    from nicegui import ui
    from pages.options import handoff
    sent = _recording(monkeypatch)
    handoff.set_pending_swing("NVDA")
    card = _render_page(_PAYLOAD)
    assert [a["symbol"] for a in sent] == ["NVDA"]
    _publish({**_PAYLOAD, "symbol": "NVDA", "params": sent[-1]})
    _fire_poll(card)
    assert _widgets(card, ui.input)[0].value == "NVDA"
    _focusout(card)
    assert len(sent) == 1


def test_an_ask_with_no_symbol_draws_no_chooser(monkeypatch):
    card = _render_page({**_ASK, "symbol": ""})
    sent = _recording(monkeypatch)
    assert _chooser_buttons(card) == {}
    assert sent == []


# ------------------------------------------------------------- the checklist
# A Finder put credit spread in the shape the service publishes it: the
# producer's keys (``strategy_scanner.adapt_credit_spread`` over a
# ``screen_spreads`` row, dumped 2026-09-15), ``fit_score`` from the Finder's
# scorer, and ``compute.stamp_candidate``'s stamps. Its risk ($190) fits the
# $250 per-trade cap and its short strike sits beyond the board's put wall, so
# with every view published it reads Clear.
_FINDER_PCS = {
    "id": "ORCL_0_PCS_90.0", "symbol": "ORCL", "type": "PCS", "trade_type": "SWING",
    "group": "VERTICAL", "family": "VERTICAL", "strategy_label": "Put Credit Spread",
    "bias": "bullish", "expiration": "2026-09-27", "dte": 12,
    "short_strike": 90.0, "long_strike": 85.0, "width": 5.0, "credit": 2.34,
    "net_credit": 234.0, "net_debit": None, "max_profit": 231.4, "max_loss": 268.6,
    "pop_pct": 81.2, "composite_score": 70.0, "fit_score": 64.0, "grade": "Good",
    "iv_rank": 55.0, "net_vega": 0.0, "underlying_price": 100.0, "breakevens": [87.66],
    "legs": [{"kind": "put", "side": "short", "strike": 90.0, "expiration": "2026-09-27",
              "qty": 1, "mark": 3.01, "delta": -0.1875},
             {"kind": "put", "side": "long", "strike": 85.0, "expiration": "2026-09-27",
              "qty": 1, "mark": 0.67, "delta": 0}],
    "ledger_risk_basis": {"per_share": 1.9}, "ledger_risk_per_contract": 190.0,
    "friction_pct": 3.4, "em_to_expiry": 6.0, "vol_floor": 30,
    "earnings_status": "none_scheduled", "earnings_date": None, "iv_rank_known": True}
_CHECK_CAPS = {"limits": {"max_positions_per_symbol": 3, "max_risk_per_symbol": 750.0,
                          "max_positions_per_expiry": 5, "max_positions_per_sector": 5,
                          "max_risk_per_sector": 1500.0, "max_deployed_risk_pct": 0.2,
                          "max_risk_per_trade": 250.0},
               "equity": 25000.0, "open": [], "sectors": {"ORCL": "IT"},
               "unmapped_prefix": "?"}
_CHECK_BOARD = {"rows": [{"symbol": "ORCL", "spot": 100.0, "put_wall": 92.0,
                          "call_wall": 120.0, "gex_regime": "above", "trend_dir": 0.4,
                          "trend_state": "up"}]}


def _pcs(i, **over):
    return {**_FINDER_PCS, "id": f"p{i:03d}", "max_loss": 200.0 + i,
            "composite_score": 50.0 + (i % 40), **over}


@pytest.fixture(autouse=True)
def fresh_feed(monkeypatch):
    """checks_feed's memos are module-level and keyed on a view's VERSION, which a
    fresh fake bus restarts at 1 - so a memo left by another test would hand back
    that test's payload."""
    from pages.options import checks_feed
    monkeypatch.setattr(checks_feed, "_memos", {v: {} for v in checks_feed._memos})
    return checks_feed


def _publish_context(caps=True):
    bus = bus_client.bus()
    bus.cache_set("cache:options:matrix", _CHECK_BOARD)
    bus.cache_set("cache:sentiment:regime", {"direction": 1})
    bus.cache_set("cache:options:calibration", {"by_bucket": {}})
    if caps:
        bus.cache_set("cache:options:ledger_caps", _CHECK_CAPS)


def _render_with_context(payload, **context):
    from nicegui import ui
    bus_client.reset()
    _publish_context(**context)
    if payload is not None:
        _publish(payload)
    with ui.card() as card:
        swing.render()
    return card


def _marked_timer(card, mark):
    from nicegui import ui
    (timer,) = [t for t in card.descendants()
                if isinstance(t, ui.timer) and mark in t._markers]
    return timer


def _run_checks_tick(card):
    import asyncio
    timer = _marked_timer(card, swing.CHECKS_TICK_MARK)
    with card:
        asyncio.run(timer.callback())


def _fire_checks_refresh(card):
    timer = _marked_timer(card, swing.CHECKS_REFRESH_MARK)
    with card:
        timer.callback()


def _switch(card):
    from nicegui import ui
    (switch,) = _widgets(card, ui.switch)
    return switch


def _table(card):
    from nicegui import ui
    (table,) = _widgets(card, ui.table)
    return table


def _count_context_reads(monkeypatch, feed):
    reads = []
    real = feed.read_context
    monkeypatch.setattr(feed, "read_context", lambda: (reads.append(1), real())[1])
    return reads


def test_the_list_carries_a_checks_chip_with_the_paper_book_line(fresh_feed):
    from pages.options import checks
    card = _render_with_context({**_PAYLOAD, "symbol": "ORCL",
                                 "signals": [_FINDER_PCS, _NAKED]})
    _run_checks_tick(card)
    rows = {r["id"]: r for r in _table(card).rows}
    ctx = fresh_feed.read_context()

    pcs = rows[_FINDER_PCS["id"]]
    assert pcs["_allow_paper"] is True
    items = fresh_feed.checks_for({**_FINDER_PCS, "_allow_paper": True}, ctx)
    assert "book" in {c["key"] for c in items}
    assert pcs["checks"] == checks.verdict(items)["text"] == "Clear · 8 checked"
    assert pcs["_checks_short"] == "Clear · 8 of 8" and pcs["_checks_clear"] is True
    # Handed the bare signal, the book line would silently drop out of the count.
    assert "book" not in {c["key"] for c in fresh_feed.checks_for(_FINDER_PCS, ctx)}

    naked = rows["sp"]
    assert naked["_allow_paper"] is False
    naked_items = fresh_feed.checks_for({**_NAKED, "_allow_paper": False}, ctx)
    assert "book" not in {c["key"] for c in naked_items}
    assert naked["checks"] == checks.verdict(naked_items)["text"]


def test_a_new_answer_is_stamped_at_once_from_the_last_context_read(monkeypatch, fresh_feed):
    """The answer paints on the loop with no Redis read of its own: it stamps from
    the context the page last read (gate included), then asks for a fresh read."""
    card = _render_with_context({**_PAYLOAD, "symbol": "ORCL", "signals": [_pcs(1)]})
    _run_checks_tick(card)
    reads = _count_context_reads(monkeypatch, fresh_feed)
    _publish({**_PAYLOAD, "symbol": "ORCL", "signals": [_pcs(5), _NAKED]})
    _fire_poll(card)
    rows = {r["id"]: r for r in _table(card).rows}
    assert reads == []
    assert rows["p005"]["checks"] == "Clear · 8 checked"          # the book line counted
    assert rows["sp"]["_allow_paper"] is False
    _run_checks_tick(card)
    assert reads == [1]


def test_a_chip_click_reuses_the_stamps_rather_than_checking_every_row_again(monkeypatch,
                                                                            fresh_feed):
    from pages.options import checks_table
    card = _render_with_context({**_PAYLOAD, "symbol": "ORCL",
                                 "signals": [_pcs(1, group="VERTICAL"), _FLY]})
    _run_checks_tick(card)
    built = []
    real = fresh_feed.checks_for
    monkeypatch.setattr(fresh_feed, "checks_for",
                        lambda row, ctx: (built.append(row["id"]), real(row, ctx))[1])
    _click(_buttons(card)["Butterflies & condors 1"], card)
    _click(_buttons(card)["All 2"], card)
    assert built == []
    assert {r["id"] for r in _table(card).rows} == {"p001", "fly"}
    assert all(r["checks"] for r in _table(card).rows)
    assert checks_table.CHECK_FIELDS[0] == "checks"


def test_the_checks_column_uses_the_shared_slot_and_sits_before_grade():
    from pages.options import checks_table
    card = _render_page(_PAYLOAD)
    table = _table(card)
    names = [c["name"] for c in table.columns]
    assert names[names.index("grade") - 1] == "checks"
    assert swing._CHECKS_SLOT is checks_table.CHECKS_SLOT
    assert "body-cell-checks" in table.slots


def test_the_switch_says_what_it_hides():
    from nicegui import ui
    from pages.options import checks_table
    card = _render_page(_PAYLOAD)
    switch = _switch(card)
    assert switch.value is False and switch.text == "Only clear"
    (tip,) = [e for e in switch.descendants() if isinstance(e, ui.tooltip)]
    assert tip.text == checks_table.ONLY_CLEAR_TIP


def test_only_clear_filters_the_stored_rows_without_a_read_or_a_scan(monkeypatch, fresh_feed):
    signals = [_pcs(i, friction_pct=3.4 if i % 2 else 30.0) for i in range(120)]
    card = _render_with_context({**_PAYLOAD, "symbol": "ORCL", "signals": signals})
    _run_checks_tick(card)
    table = _table(card)
    assert table.pagination["rowsNumber"] == 120
    _request_page(card, {"sortBy": "max_loss", "descending": True, "page": 2,
                         "rowsPerPage": 50})
    sent = []
    monkeypatch.setattr(bus_client, "request", lambda *a, **k: sent.append(a))
    reads = _count_context_reads(monkeypatch, fresh_feed)

    _switch(card).value = True
    assert table.pagination["rowsNumber"] == 60
    assert table.rows and all(r["_checks_clear"] for r in table.rows)
    # The reader's sort and page survive the filter.
    assert table.pagination["page"] == 2 and table.pagination["sortBy"] == "max_loss"
    losses = [r["_max_loss_n"] for r in table.rows]
    assert losses == sorted(losses, reverse=True)

    _switch(card).value = False
    assert table.pagination["rowsNumber"] == 120 and table.pagination["page"] == 2
    assert sent == [] and reads == []


def test_an_emptied_only_clear_list_says_why_and_the_count_line_says_how_many(fresh_feed):
    from nicegui import ui
    payload = {**_PAYLOAD, "symbol": "ORCL", "signals": [_pcs(1, friction_pct=30.0),
                                                         _pcs(2, friction_pct=30.0)]}
    card = _render_with_context(payload)
    _run_checks_tick(card)
    table = _table(card)
    assert {r["_checks_state"] for r in table.rows} == {"warn"}
    counts = swing.fv.summary_facts(payload)["counts"]
    (line,) = [e for e in _widgets(card, ui.label) if e.text == counts]

    _switch(card).value = True
    assert table.rows == []
    assert table.props["no-data-label"] == "No row is fully clear — 2 hidden by Only clear."
    assert line.text == f"{counts} · 0 of 2 shown · 2 hidden by Only clear"

    _switch(card).value = False
    assert table.props["no-data-label"] == swing.fv.no_data_label(payload)
    assert line.text == counts and len(table.rows) == 2


def test_a_refresh_view_moving_restamps_and_keeps_the_page_and_sort(monkeypatch, fresh_feed):
    card = _render_with_context({**_PAYLOAD, "symbol": "ORCL",
                                 "signals": [_pcs(i) for i in range(120)]}, caps=False)
    _run_checks_tick(card)
    table = _table(card)
    assert table.rows[0]["_checks_short"] == "Partly checked"   # no caps view yet
    _request_page(card, {"sortBy": "max_loss", "descending": True, "page": 2,
                         "rowsPerPage": 50})
    before = [r["id"] for r in table.rows]
    sent = []
    monkeypatch.setattr(bus_client, "request", lambda *a, **k: sent.append(a))

    bus_client.bus().cache_set("cache:options:ledger_caps", _CHECK_CAPS)
    _fire_poll(card)                    # the probe sees the caps view move...
    _run_checks_tick(card)              # ...and the tick re-stamps, off the loop
    assert [r["id"] for r in table.rows] == before
    assert table.pagination["page"] == 2 and table.pagination["sortBy"] == "max_loss"
    assert table.pagination["descending"] is True
    assert {r["_checks_short"] for r in table.rows} == {"Clear · 8 of 8"}
    assert sent == []                   # a re-stamp never re-scans


def test_the_board_timer_restamps_only_when_the_board_moved(monkeypatch, fresh_feed):
    card = _render_with_context({**_PAYLOAD, "symbol": "ORCL", "signals": [_pcs(1)]})
    _run_checks_tick(card)
    reads = _count_context_reads(monkeypatch, fresh_feed)

    _fire_checks_refresh(card)
    _run_checks_tick(card)
    assert reads == []                  # the board has not moved: nothing read

    bus_client.bus().cache_set("cache:options:matrix",
                               {"rows": [{**_CHECK_BOARD["rows"][0], "spot": 101.0}]})
    _fire_checks_refresh(card)
    _run_checks_tick(card)
    assert reads == [1]
    _run_checks_tick(card)
    assert reads == [1]                 # once per move, not once per tick


def test_a_restamp_that_read_under_a_newer_list_never_paints_the_old_rows(monkeypatch,
                                                                          fresh_feed):
    from nicegui import run
    card = _render_with_context({**_PAYLOAD, "symbol": "ORCL",
                                 "signals": [_pcs(1), _pcs(2)]})
    _run_checks_tick(card)
    newer = {**_PAYLOAD, "symbol": "ORCL", "signals": [_pcs(7), _pcs(8), _pcs(9)]}
    real = run.io_bound

    async def io_bound_racing_an_answer(fn, *args):
        result = fn(*args)
        _publish(newer)                 # a fresh scan's answer lands mid-read
        _fire_poll(card)
        return result

    bus_client.bus().cache_set("cache:options:ledger_caps", {**_CHECK_CAPS, "equity": 1.0})
    _fire_poll(card)
    monkeypatch.setattr(run, "io_bound", io_bound_racing_an_answer)
    _run_checks_tick(card)
    table = _table(card)
    assert sorted(r["id"] for r in table.rows) == ["p007", "p008", "p009"]

    monkeypatch.setattr(run, "io_bound", real)
    _run_checks_tick(card)              # the newer list is stamped against the new read
    assert sorted(r["id"] for r in table.rows) == ["p007", "p008", "p009"]
    assert {r["_checks_state"] for r in table.rows} == {"neg"}   # equity 1.0: blocked


def _race_restamp(monkeypatch, card, during):
    """Run one checks tick whose off-loop read lets ``during`` happen mid-read."""
    from nicegui import run
    real = run.io_bound

    async def racing(fn, *args):
        result = fn(*args)
        during()
        return result

    monkeypatch.setattr(run, "io_bound", racing)
    try:
        _run_checks_tick(card)
    finally:
        monkeypatch.setattr(run, "io_bound", real)


def test_a_fresh_tab_s_first_answer_waits_for_the_first_read_then_stamps():
    """No context read yet: nothing is stamped (the cell shows its dash) rather
    than every row reading "Partly checked" for the first half second."""
    card = _render_with_context({**_PAYLOAD, "symbol": "ORCL", "signals": [_pcs(1)]})
    table = _table(card)
    (row,) = table.rows
    assert "_checks_state" not in row and "_checks_short" not in row
    _switch(card).value = True
    assert table.rows == []                             # Only clear fails closed
    assert table.props["no-data-label"] == (
        "The checks haven't loaded yet — turn off Only clear to see all 1.")
    _switch(card).value = False
    _run_checks_tick(card)
    (row,) = table.rows
    assert row["_checks_short"] == "Clear · 8 of 8"


def test_the_tick_reads_nothing_while_the_list_is_empty(monkeypatch, fresh_feed):
    card = _render_with_context(None)
    reads = _count_context_reads(monkeypatch, fresh_feed)
    _run_checks_tick(card)
    _run_checks_tick(card)
    assert reads == []
    _publish({**_PAYLOAD, "symbol": "ORCL", "signals": [_pcs(1)]})
    _fire_poll(card)
    _run_checks_tick(card)
    assert reads == [1]
    assert _table(card).rows[0]["_checks_short"] == "Clear · 8 of 8"


def test_a_toggle_mid_restamp_refilters_the_fresh_rows(monkeypatch):
    signals = [_pcs(i, friction_pct=3.4 if i % 2 else 30.0) for i in range(6)]
    card = _render_with_context({**_PAYLOAD, "symbol": "ORCL", "signals": signals},
                                caps=False)
    _run_checks_tick(card)
    table = _table(card)
    assert not [r for r in table.rows if r["_checks_clear"]]    # no caps: none clear
    bus_client.bus().cache_set("cache:options:ledger_caps", _CHECK_CAPS)
    _fire_poll(card)
    _race_restamp(monkeypatch, card, lambda: setattr(_switch(card), "value", True))
    assert sorted(r["id"] for r in table.rows) == ["p001", "p003", "p005"]
    assert all(r["_checks_short"] == "Clear · 8 of 8" for r in table.rows)
    assert table.pagination["rowsNumber"] == 3


def test_a_chip_click_mid_restamp_drops_the_stale_copies(monkeypatch, fresh_feed):
    from pages.options import checks
    card = _render_with_context({**_PAYLOAD, "symbol": "ORCL",
                                 "signals": [_pcs(1, group="VERTICAL"), _FLY]}, caps=False)
    _run_checks_tick(card)
    bus_client.bus().cache_set("cache:options:ledger_caps", _CHECK_CAPS)
    _fire_poll(card)
    _race_restamp(monkeypatch, card,
                  lambda: _click(_buttons(card)["Butterflies & condors 1"], card))
    table = _table(card)
    assert [r["id"] for r in table.rows] == ["fly"]
    _run_checks_tick(card)                              # the chip's list, stamped next
    (row,) = table.rows
    expected = fresh_feed.checks_for({**_FLY, "_allow_paper": True},
                                     fresh_feed.read_context())
    assert row["id"] == "fly" and row["checks"] == checks.verdict(expected)["text"]
    assert "book" in {c["key"] for c in expected}


def test_a_scan_requested_mid_restamp_keeps_its_empty_list(monkeypatch, fresh_feed):
    card = _render_with_context({**_PAYLOAD, "symbol": "ORCL", "signals": [_pcs(1)]},
                                caps=False)
    _run_checks_tick(card)
    bus_client.bus().cache_set("cache:options:ledger_caps", _CHECK_CAPS)
    _fire_poll(card)
    _race_restamp(monkeypatch, card, lambda: _scan(card, monkeypatch, "msft"))
    table = _table(card)
    assert table.rows == []
    assert table.props["no-data-label"] == swing.scanning_text("MSFT")
    reads = _count_context_reads(monkeypatch, fresh_feed)
    _run_checks_tick(card)
    assert reads == [] and table.rows == []


def test_a_chosen_answer_landing_mid_restamp_wins(monkeypatch):
    from nicegui import ui
    card = _render_with_context(None, caps=False)
    sent = _recording(monkeypatch)
    _publish(_ASK)
    _fire_poll(card)
    _click(_chooser_buttons(card)[_NEXT_90], card)
    _publish(_chosen(sent[-1]))
    _fire_poll(card)
    _run_checks_tick(card)
    table = _table(card)
    assert {r["id"] for r in table.rows} == {"fly", "sp"}
    bus_client.bus().cache_set("cache:options:ledger_caps", _CHECK_CAPS)
    _fire_poll(card)

    def pick_and_answer():
        (change,) = _change_buttons(card)
        _click(change, card)
        _click(_chooser_buttons(card)[_ALL_CHAIN], card)
        _publish(_chosen(sent[-1], signals=[_pcs(3, symbol="$SPX")]))
        _fire_poll(card)

    _race_restamp(monkeypatch, card, pick_and_answer)
    assert sent[-1]["expiry_choice"] == "all"
    assert [r["id"] for r in table.rows] == ["p003"]
    assert "_checks_state" in table.rows[0]             # stamped from the last read
    assert any("Everything" in e.text for e in _widgets(card, ui.label))
    _run_checks_tick(card)
    assert [r["id"] for r in table.rows] == ["p003"]


def test_a_finder_selection_hands_the_panel_its_paper_gate_so_the_book_line_shows(monkeypatch):
    """The Finder holds no context until its first re-stamp lands, so the panel
    reads one OFF the loop (run.io_bound, faked here and run at once)."""
    import asyncio
    from nicegui import run, ui
    from pages.options import checks_feed, detail
    cold = {"matrix": None, "regime": None, "calibration": None, "caps": None}
    reads = []

    async def fake_io_bound(fn, *args, **kwargs):
        reads.append(fn)
        return cold
    monkeypatch.setattr(run, "io_bound", fake_io_bound)
    monkeypatch.setattr(detail, "_spawn", asyncio.run)
    card = _render_page(_PAYLOAD)
    _row_click(card, "fly")                          # a butterfly may go to Paper
    labels = [e.text for e in _widgets(card, ui.label)]
    assert reads == [checks_feed.read_context]
    assert "Paper book" in labels
    assert "Unchecked" in labels                      # every view cold: no verdict
    _row_click(card, "sp")                           # a naked short: analysis only
    labels = [e.text for e in _widgets(card, ui.label)]
    assert "Paper book" not in labels and "Earnings" in labels


def test_the_finder_hands_its_held_context_and_refreshes_the_open_checklist():
    import inspect
    src = inspect.getsource(swing.render)
    assert 'ctx=checks["ctx"]' in src
    assert "candidate=" in src
    assert "detail_panel.refresh_checks(ctx)" in src


# ── the panel's checklist follows the page (review follow-ups) ──────────────
def test_the_finder_candidate_takes_the_gate_from_the_row_finder_rows_built():
    from pages.options import detail
    sig = dict(_FINDER_PCS)
    by_id = {sig["id"]: sig}
    # A row whose gate says closed: the candidate must follow the ROW, not re-derive
    # the gate from the structure name.
    rows = [{"id": sig["id"], "_allow_paper": False}]
    cand = swing.checklist_candidate_for(sig["id"], by_id, rows)
    assert cand["_allow_paper"] is False and cand["id"] == sig["id"]
    assert cand == detail.checklist_candidate(sig, False)
    # Not in the list (a pick card hidden by a strategy chip): the gate comes from
    # the same row builder the list uses.
    built = swing.finder_rows([{**sig, "payoff_curve": None}])[0]["_allow_paper"]
    assert swing.checklist_candidate_for(sig["id"], by_id, [])["_allow_paper"] is built
    assert swing.checklist_candidate_for("gone", by_id, rows) is None


def test_the_finder_no_longer_recomputes_the_paper_gate_for_the_panel():
    import inspect
    assert "in strategy_table._PAPER_TYPES" not in inspect.getsource(swing.render)


def _finder_panel_labels(card):
    from nicegui import ui
    return [e.text for e in _widgets(card, ui.label)]


def test_a_new_answer_without_the_open_row_says_it_left_and_gives_no_verdict(fresh_feed):
    from pages.options import checks, detail
    card = _render_with_context({**_PAYLOAD, "symbol": "ORCL",
                                 "signals": [_FINDER_PCS, _NAKED]})
    _run_checks_tick(card)
    _row_click(card, _FINDER_PCS["id"])
    assert "Paper book" in _finder_panel_labels(card)
    # Another answer lands while the panel is open, without that row.
    _publish({**_PAYLOAD, "symbol": "ORCL", "signals": [_NAKED]})
    _fire_poll(card)
    labels = _finder_panel_labels(card)
    assert detail.GONE_FINDER_TEXT in labels
    assert not set(checks.LABELS.values()) & set(labels)
    # The re-stamp that follows does not bring the old verdict back.
    _run_checks_tick(card)
    labels = _finder_panel_labels(card)
    assert detail.GONE_FINDER_TEXT in labels and "Paper book" not in labels


# ── the page kit (Phase 2, Task 6 — 2026-09-20) ─────────────────────────────
# Every render test below reads only ITS OWN render: ``_render_page`` builds the
# page inside a fresh ``ui.card()`` and the helpers walk that card's
# descendants, never ``ui.context.client.elements`` — which is the auto-index
# client the whole test module shares, and would hand back whatever another
# page's kit region left behind.


def test_the_finder_frame_is_the_page_kit_and_names_the_page():
    """Nothing on screen named this page: the tab strip above it carries the
    Options group's children, and the Finder's own title went in the 2026-07-11
    dead-space cleanup."""
    src = inspect.getsource(swing.render)
    assert "kit.page()" in src
    assert 'kit.header(screen_names.name("/options/swing"), view=SWING_VIEW, stale=False)' in src
    # The page's own link styling goes with it.
    assert not hasattr(swing, "CHANGE_LINK")


def test_the_scan_bar_is_the_kit_control_bar():
    from pages.options import theme
    card = _render_page()
    bar = _scan_bar(card)
    assert set(theme.CARD.split()) <= set(bar._classes)
    assert "items-end" in bar._classes and "flex-wrap" in bar._classes


def test_the_advanced_fields_stay_inside_the_scan_card():
    """A full-width child of the wrapping control bar takes a line of its own, so
    Advanced keeps the card it has always been folded into rather than becoming a
    second panel under it."""
    from nicegui import ui
    card = _render_page()
    (adv,) = _widgets(card, ui.expansion)
    assert "w-full" in adv._classes
    assert adv in list(_scan_bar(card).descendants())


def test_scan_is_the_pages_primary_kit_button():
    from pages.options import theme
    card = _render_page()
    scan = _buttons(card)["Scan"]
    assert set(theme.BTN_PRIMARY.split()) <= set(scan._classes)
    assert "unelevated" in scan.props and "no-caps" in scan.props
    assert scan.props.get("icon") == "search"
    # The hand-set 40px height goes: the bar is ``items-end``, so every control
    # sits on one baseline whatever its height, and the Go button is the app's
    # size rather than the pill boxes'.
    assert "h-10" not in scan._classes and "px-4" not in scan._classes


def test_the_status_line_sits_under_the_header_not_inside_the_scan_bar(monkeypatch):
    from nicegui import ui
    from pages.options import theme
    card = _render_page()
    monkeypatch.setattr(bus_client, "request", lambda *a, **k: None)
    _click(_buttons(card)["Scan"], card)
    _fire_scan_timeout(card)
    (status,) = [e for e in _widgets(card, ui.label) if e.text == swing.SCAN_SLOW]
    assert theme.EYEBROW.split()[0] in status._classes
    assert status not in list(_scan_bar(card).descendants())


def test_the_before_any_scan_line_is_the_apps_one_empty_state():
    from nicegui import ui
    from pages import ui_kit as kit
    card = _render_page()
    (line,) = [e for e in _widgets(card, ui.label) if e.text == swing.EMPTY_PROMPT]
    assert set(kit.EMPTY.split()) <= set(line._classes)


def test_a_card_action_is_a_kit_button_that_does_not_also_select_the_card():
    """``click.stop`` is load-bearing and ``kit.button`` wires a PLAIN click, so
    the handler is attached to the returned element instead of passed in."""
    from pages.options import theme
    card = _render_page(_PAYLOAD)
    from nicegui import ui
    for text, icon in (("Calculator", "calculate"), ("Paper", "request_quote")):
        # The detail panel's footer holds a Calculator too (audit UI-18/20/21);
        # the card's is the one with a ``click.stop`` listener.
        on_cards = [w for w in _widgets(card, ui.button) if getattr(w, "text", "") == text
                    and w not in list(_panel_actions(card))]
        assert on_cards, text
        for b in on_cards:
            assert set(theme.BTN.split()) <= set(b._classes), text
            assert "unelevated" in b.props and "no-caps" in b.props, text
            assert b.props.get("icon") == icon
            (listener,) = list(b._event_listeners.values())
            assert listener.type == "click.stop", text


def test_the_chooser_picks_are_kit_buttons_and_an_empty_choice_is_disabled():
    from pages.options import theme
    card = _render_page(_ASK)
    picks = _chooser_buttons(card)
    assert len(picks) == 4
    for text, b in picks.items():
        assert set(theme.BTN.split()) <= set(b._classes), text
        assert "unelevated" in b.props and "no-caps" in b.props, text
    disabled = [t for t, b in picks.items() if b.props.get("disable")]
    assert disabled == ["Monthlies only · 0"]         # zero expirations to scan


def test_a_clicked_row_carries_the_selected_accent():
    """The one real gap the kit closes here: the row click opened the detail
    panel and left the list with nothing marked, so a reader reading the panel
    had lost which row it was about."""
    from pages import ui_kit as kit
    card = _render_page(_PAYLOAD)
    table = _table(card)
    assert table._props[":table-row-class-fn"] == kit.ROW_CLASS_FN
    _row_click(card, "fly")
    assert {r["id"]: r["_selected"] for r in table.rows} == {"fly": True, "sp": False}
    _row_click(card, "sp")
    assert {r["id"]: r["_selected"] for r in table.rows} == {"fly": False, "sp": True}


def test_the_mark_follows_the_page_and_a_new_scan_clears_it(monkeypatch):
    card = _render_page({**_PAYLOAD, "signals": _many(120)})
    table = _table(card)
    page3 = {"sortBy": None, "descending": False, "page": 3, "rowsPerPage": 50}
    _request_page(card, page3)
    picked = table.rows[0]["id"]
    _row_click(card, picked)
    assert [r["id"] for r in table.rows if r["_selected"]] == [picked]
    _request_page(card, {**page3, "page": 1})
    assert not any(r["_selected"] for r in table.rows)   # not on this page
    _request_page(card, page3)
    assert [r["id"] for r in table.rows if r["_selected"]] == [picked]
    # A new scan is a new list; nothing under it is the row that was selected.
    _scan(card, monkeypatch, "msft")
    _publish({**_PAYLOAD, "symbol": "MSFT", "signals": _many(120)})
    _fire_poll(card)
    assert not any(r["_selected"] for r in table.rows)


def test_a_card_click_marks_the_row_the_card_stands_for():
    card = _render_page(_PAYLOAD)
    table = _table(card)
    (grid,) = [e for e in card.descendants() if "grid" in e._classes]
    _click(next(iter(grid.default_slot.children)), card)
    assert [r["id"] for r in table.rows if r["_selected"]] == ["fly"]


def test_the_ranked_list_still_pages_server_side():
    """MUST NOT CHANGE — green before and after the kit migration.
    ``rowsNumber`` is the key that puts Quasar in server mode; without it a page
    or sort click would page CLIENT-side over the rows already sent, which is
    exactly what ``PAGE_SIZE`` exists to prevent (a 510-row answer is ~1.96 MB
    against ~190 KB for a page)."""
    card = _render_page({**_PAYLOAD, "signals": _many(120)})
    table = _table(card)
    assert table.pagination["rowsNumber"] == 120
    assert table.pagination["rowsPerPage"] == swing.PAGE_SIZE
    assert table.props["rows-per-page-options"] == [swing.PAGE_SIZE]
    assert table.props.get("hide-pagination") is False


def test_an_empty_list_is_already_in_server_mode():
    """MUST NOT CHANGE - green before and after. A cold page has to be in server
    mode BEFORE its first answer: Quasar reads the mode off the pagination it is
    given, so a page click on a client-mode table would never ask the page for
    its rows. Its own test because one fake bus serves a whole test - a second
    render inside this one would still see the first payload."""
    table = _table(_render_page())
    assert table.pagination["rowsNumber"] == 0
    assert set(table.pagination) == {"sortBy", "descending", "page",
                                     "rowsPerPage", "rowsNumber"}


def test_the_empty_label_is_still_written_straight_to_props():
    """MUST NOT CHANGE — green before and after. ``kit.table`` does not model a
    no-data label, and a props STRING would be re-parsed, so a quote typed into
    the Symbol box would break it (the sibling quote test). The direct write has
    to survive the migration."""
    src = inspect.getsource(swing.render)
    assert 'table._props["no-data-label"] = text' in src
    assert "no-data-label=" not in src


def test_the_pill_and_the_filter_chip_are_the_only_raw_buttons_left():
    """The two the guard's ALLOWED keeps, each with its reason written there: the
    segmented pill's selected state is a class SWAP (SEG_ON / SEG_OFF) and the
    strategy chip's is a tone swap (BADGE_ACCENT / BADGE_MUTED). ``kit.button``'s
    four kinds carry no selected state, so routing either through it would mean a
    page-side swap over ``button_classes(...)`` — the drift the kit exists to
    stop. The pills also carry ``font-normal``, which ``kit.button`` never emits
    and ``test_the_scan_bar_uses_pill_groups_not_quasar_toggles`` pins."""
    import ast
    calls = [n for n in ast.walk(ast.parse(inspect.getsource(swing)))
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
             and isinstance(n.func.value, ast.Name) and n.func.value.id == "ui"
             and n.func.attr == "button"]
    assert len(calls) == 2


def test_the_wait_stays_build_busy_with_the_scans_own_ceiling():
    """MUST NOT CHANGE — green before and after, and the reason ``kit.region`` is
    not used here. The kit's backstop is 30 s and it has no ``elapsed_label``: a
    whole-chain $SPX scan measured 40 s live, and the running count
    (test_the_counter_names_the_current_request_s_symbol) is this page's answer
    to "a static message for ninety seconds is indistinguishable from a hang"."""
    src = inspect.getsource(swing.render)
    assert "_busy.build_busy(" in src and "kit.region(" not in src
    assert "elapsed_label=" in src
    assert swing.SCAN_TIMEOUT_SEC == 180


def test_the_split_bars_encodings_are_untouched():
    """MUST NOT CHANGE — green before and after. The risk/reward bar's two fills
    are the app's P/L red and green and the tick marks its zero point: all three
    encode a value, not a frame."""
    assert swing._LOSS_FILL == f"bg-[{NEG_HEX}]"
    assert swing._PROFIT_FILL == f"bg-[{POS_HEX}]"
    assert swing.SPLIT_TICK.startswith("w-[2px] h-3 shrink-0 bg-[")


def test_the_finder_css_survives_because_both_rules_are_load_bearing():
    """MUST NOT CHANGE — green before and after. ``max-height:none`` uncaps this
    list from the app-wide 65vh, and the focus-helper rule kills a full-width
    grey slab on the Advanced header that no prop turns off."""
    assert ".finder-table .q-table__middle { max-height: none; }" in swing.FINDER_CSS
    assert ".finder-advanced .q-focus-helper { display: none; }" in swing.FINDER_CSS


def test_the_never_cleared_list_box_still_hosts_the_dialog_and_the_timeout():
    """MUST NOT CHANGE — green before and after. A ui.dialog and a ui.timer are
    both built in their SENDER's slot, and a chooser pick's sender is cleared
    away with the grid it sat in; ``list_box`` is the one container this page
    never clears."""
    src = inspect.getsource(swing.render)
    # Three: the list itself, the Paper dialog, and the scan-timeout timer.
    assert src.count("with list_box:") == 3
    assert "list_box.clear()" not in src
