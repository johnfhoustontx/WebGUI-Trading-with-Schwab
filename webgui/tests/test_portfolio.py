"""Tests for the Portfolio page pure display builders + render API.

The engine orchestration + formatting live in ``services/portfolio_svc``; this
page is a Tier-3 reader that renders the service's already-formatted rows. Only
its pure transforms (status badges, suggestion detail, column defs) and the
``render`` callable are exercised here.
"""
from pages import portfolio


def test_proxy_status():
    up_text, up_color = portfolio.proxy_status({"proxy_up": True})
    assert "up" in up_text.lower() and up_color == portfolio.UP_COLOR
    down_text, down_color = portfolio.proxy_status({"proxy_up": False})
    assert "down" in down_text.lower() and down_color == portfolio.DOWN_COLOR
    assert portfolio.proxy_status(None)[0]  # tolerates None payload


def test_stream_status():
    live_text, live_color = portfolio.stream_status({"streaming": True})
    assert "live" in live_text.lower() and live_color == portfolio.UP_COLOR
    off_text, off_color = portfolio.stream_status({"streaming": False})
    assert off_color == portfolio.MUTED_COLOR


def test_proxy_stream_status_classes():
    # proxy: up -> TXT_UP, down -> TXT_DOWN
    up_text, up_cls = portfolio.proxy_status_class({"proxy_up": True})
    assert "up" in up_text.lower() and up_cls == portfolio.TXT_UP
    down_text, down_cls = portfolio.proxy_status_class({"proxy_up": False})
    assert "down" in down_text.lower() and down_cls == portfolio.TXT_DOWN
    # stream: live -> TXT_UP, else -> TXT_MUTED
    live_text, live_cls = portfolio.stream_status_class({"streaming": True})
    assert "live" in live_text.lower() and live_cls == portfolio.TXT_UP
    _off_text, off_cls = portfolio.stream_status_class({"streaming": False})
    assert off_cls == portfolio.TXT_MUTED
    # the remove-set contains all three local text classes
    for cls in (portfolio.TXT_UP, portfolio.TXT_DOWN, portfolio.TXT_MUTED):
        assert cls in portfolio.STATUS_TEXT_CLASSES


def test_suggestion_text_joins_reasons():
    suggestions = {"AAPL": [{"action": "TRIM", "reason": "too big"},
                            {"action": "HOLD", "reason": "ok"}]}
    txt = portfolio.suggestion_text(suggestions, "AAPL")
    assert "[TRIM] too big" in txt
    assert "[HOLD] ok" in txt


def test_suggestion_text_empty_and_unselected():
    assert "no suggestions" in portfolio.suggestion_text({}, "AAPL").lower()
    assert "no suggestions" in portfolio.suggestion_text({"AAPL": []}, "AAPL").lower()
    # nothing selected -> a prompt, not a crash
    assert "select" in portfolio.suggestion_text({}, None).lower()


def test_columns_have_required_keys():
    for cols in (portfolio.HOLDINGS_COLS, portfolio.SECTOR_COLS,
                 portfolio.PERF_COLS):
        assert cols
        assert all({"name", "label", "field"} <= set(c) for c in cols)


def test_status_line_counts_holdings():
    line = portfolio.status_line({"holdings_rows": [{"symbol": "AAPL"},
                                                    {"symbol": "MSFT"}],
                                  "errors": []})
    assert "2" in line
    # an error surfaces in the status line
    err_line = portfolio.status_line({"holdings_rows": [], "errors": ["down"]})
    assert "down" in err_line


def test_status_line_tolerates_none():
    assert isinstance(portfolio.status_line(None), str)


def test_render_is_callable():
    assert callable(portfolio.render)


# ── Portfolio on the page kit (Phase 5, Task 7) ──────────────────────────────
# The page called itself "Portfolio Analyzer" while the rail and the breadcrumb
# said Portfolio; it carried a description line the hover help already gives;
# its Refresh was a raw BTN_3D button with a "Refreshing…" label beside it; and
# its three tables were raw ``ui.table``s whose unaligned columns Quasar
# rendered RIGHT by default — including four LETTER GRADES.
import inspect
import pathlib

from nicegui import ui

from pages import ui_kit as kit
from pages.options import theme as _t


def _src():
    return (pathlib.Path(__file__).resolve().parents[1] / "pages"
            / "portfolio.py").read_text(encoding="utf-8")


def _render():
    """Render Portfolio and return ONLY the elements IT built.

    ``ui.context.client.elements`` is the auto-index client the whole module
    shares, so a plain ``elements.values()`` also hands back widgets another
    test's render left behind, and an assertion about "the buttons on this
    page" then passes off someone else's page (the Phase 3 Task 1
    measurement). Diffing the ids around the render is what scopes it."""
    before = set(ui.context.client.elements)
    with ui.card():
        portfolio.render()
    return [e for i, e in ui.context.client.elements.items() if i not in before]


def _ancestors(el):
    out = []
    slot = getattr(el, "parent_slot", None)
    while slot is not None:
        out.append(slot.parent)
        slot = getattr(slot.parent, "parent_slot", None)
    return out


def _buttons(els):
    return {e.text: e for e in els if isinstance(e, ui.button)}


class TestThePortfolioFrameIsTheKits:
    def test_the_title_is_the_navs_word_and_the_blurb_is_gone(self):
        """The rail, the breadcrumb and the page help all say Portfolio; only
        the page said "Portfolio Analyzer". The description line under it is
        what ``page_help`` is for — no page in the standard carries one."""
        src = inspect.getsource(portfolio.render)
        assert "kit.page()" in src
        assert 'kit.header(screen_names.name("/portfolio"), view=VIEW, stale=False)' in src
        assert "Portfolio Analyzer" not in src
        assert "Sector breakdown, vs-sector performance" not in src

    def test_the_stamp_never_goes_amber_because_the_threshold_is_contradicted(self):
        """``stale=False`` is a decision, not a default: ``alerts.py`` measures
        this view's off-hours cadence twice and the two disagree — 620 s at
        line 116, 23 s at line 146, on the SAME Sunday. A stamp that may go
        amber nightly on a healthy stack is worse than no stamp, and the nav
        badge's threshold is where that contradiction gets settled."""
        assert "stale=False" in inspect.getsource(portfolio.render)
        assert portfolio.VIEW == "portfolio:positions"

    def test_refresh_is_a_page_action_on_the_header_line(self):
        els = _render()
        btns = _buttons(els)
        assert "Refresh" in btns
        refresh = btns["Refresh"]
        header_row = _ancestors(refresh)[1]      # actions row -> header row
        title = next(e for e in els
                     if isinstance(e, ui.label) and e.text == "Portfolio")
        assert header_row in _ancestors(title), \
            "Refresh belongs in the header's actions row, beside the stamp"

    def test_refresh_holds_its_own_spinner_instead_of_a_status_word(self):
        """The "Refreshing…" write duplicated the spinner AND overwrote the
        holdings count, which nothing put back until the next repaint."""
        src = _src()
        assert "kit.set_busy(" in src
        assert "Refreshing" not in src
        els = _render()
        refresh = _buttons(els)["Refresh"]
        kit.set_busy(refresh)
        assert not refresh.enabled and "loading" in refresh.props

    def test_the_holdings_count_is_the_kits_status_line(self):
        els = _render()
        lines = [e for e in els if isinstance(e, ui.label)
                 and " ".join(e.classes) == _t.EYEBROW]
        assert any("holding(s)" in (e.text or "") for e in lines)

    def test_the_page_builds_no_raw_button_or_table_of_its_own(self):
        src = _src()
        assert "ui.button(" not in src
        assert "ui.table(" not in src


class TestThePortfolioTablesAreTheKits:
    def test_every_data_column_sorts(self):
        """First time for all three — the Momentum-leaderboard precedent."""
        for cols, numeric in ((portfolio.HOLDINGS_COLS, portfolio.HOLDINGS_NUMERIC),
                              (portfolio.OPTION_COLS, portfolio.OPTION_NUMERIC),
                              (portfolio.SECTOR_COLS, portfolio.SECTOR_NUMERIC),
                              (portfolio.PERF_COLS, portfolio.PERF_NUMERIC)):
            for c in kit.table_columns(cols, numeric=numeric):
                assert c["sortable"] is True, c["name"]

    def test_the_numbers_are_right_and_everything_else_is_left(self):
        """Quasar's column default is RIGHT, the kit's is LEFT — so a numeric
        column not named here silently moves left on this migration."""
        for cols, numeric in ((portfolio.HOLDINGS_COLS, portfolio.HOLDINGS_NUMERIC),
                              (portfolio.OPTION_COLS, portfolio.OPTION_NUMERIC),
                              (portfolio.SECTOR_COLS, portfolio.SECTOR_NUMERIC),
                              (portfolio.PERF_COLS, portfolio.PERF_NUMERIC)):
            for c in kit.table_columns(cols, numeric=numeric):
                want = "right" if c["name"] in numeric else "left"
                assert c["align"] == want, c["name"]

    def test_the_numeric_sets_name_every_column_the_service_formats_as_a_number(self):
        """Measured against ``portfolio-analyzer/src/view_model.py``: currency,
        signed currency, signed percent, weight percent and the share count."""
        assert portfolio.HOLDINGS_NUMERIC == (
            "quantity", "price", "trade_price", "total_pl",
            "total_pl_pct", "day_pl")
        assert portfolio.SECTOR_NUMERIC == ("weight", "benchmark_delta")
        assert portfolio.PERF_NUMERIC == (
            "composite", "ann_return", "vs_sector", "drawdown")

    def test_the_four_letter_grades_are_text_and_move_LEFT(self):
        """⚠ The plan called all eight Performance columns numeric. Four are
        not: ``view_model._grade_cell`` renders a 0–4 score as a LETTER
        (``evaluation.grade_letter`` → F..A) or an em dash, so Return /
        Capital / Risk / Entry hold a single character and take the same left
        alignment every other text column in the app takes. ``composite`` stays
        right — it is ``"3.4 (A)"``, a magnitude with a fixed-width suffix, so
        the decimal points still line up."""
        grades = ("grade_return", "grade_capital", "grade_risk", "grade_execution")
        for name in grades:
            assert name not in portfolio.PERF_NUMERIC
        aligned = {c["name"]: c["align"] for c
                   in kit.table_columns(portfolio.PERF_COLS,
                                        numeric=portfolio.PERF_NUMERIC)}
        for name in grades:
            assert aligned[name] == "left", name
        assert aligned["composite"] == "right"

    def test_the_holdings_column_still_counts_SHARES(self):
        """Must-not-change: ``test_shared_copy`` reads these labels, and the
        equity book counts shares, not contracts."""
        labels = {c["label"] for c in portfolio.HOLDINGS_COLS}
        assert "Shares" in labels and "Contracts" not in labels

    def test_the_stream_writes_rows_into_the_element_the_kit_returned(self):
        """The service republishes every throttled stream tick and the page
        sets ``.rows``/``.update()`` in place; ``kit.table`` returns the same
        ``ui.table``, so nothing about the SSE path changes. Its
        ``ROW_CLASS_FN`` reads ``_row_class``/``_selected``, which service rows
        carry neither of — ``undefined``, dropped by ``.filter(Boolean)``."""
        els = _render()
        tables = [e for e in els if isinstance(e, ui.table)]
        # Sectors + Performance; Holdings has no table until an account arrives.
        assert len(tables) == 2
        for t in tables:
            assert t._props[":table-row-class-fn"] == kit.ROW_CLASS_FN


class TestThePortfolioStateColoursAreTheAppsSemantics:
    def test_the_indicator_colours_are_the_theme_state_tokens(self):
        """Proxy up/down and stream live/manual are a STATE reading, not P/L —
        so they take the app's semantic colours instead of three hexes of their
        own. The names survive, which is what the pure-builder tests above are
        written against."""
        assert portfolio.TXT_UP == _t.TXT_POS
        assert portfolio.TXT_DOWN == _t.TXT_NEG
        assert portfolio.TXT_MUTED == _t.MUTED

    def test_the_hex_and_the_class_cannot_drift(self):
        """``proxy_status`` returns a hex and ``proxy_status_class`` maps it to
        a class by comparing against the same constant — so the two halves have
        to be built from one value."""
        assert portfolio.TXT_UP == f"text-[{portfolio.UP_COLOR}]"
        assert portfolio.TXT_DOWN == f"text-[{portfolio.DOWN_COLOR}]"
        assert portfolio.TXT_MUTED == f"text-[{portfolio.MUTED_COLOR}]"
        assert len({portfolio.TXT_UP, portfolio.TXT_DOWN,
                    portfolio.TXT_MUTED}) == 3


def test_the_spinner_survives_the_build_repaint():
    """MUST-NOT-CHANGE, green on both sides of this migration and measured
    before it: portfolio mounted ``build_busy`` on ``panels`` and ``_repaint``
    only sets ``.rows``, so its scrim was never deleted — 1 surviving spinner,
    against the Claude Trades page's 0 on the same probe (that page was
    removed 2026-09-22). ``kit.region`` keeps that property
    by construction: the spinner lives on ``outer`` and only ``content`` is
    ever cleared."""
    els = _render()
    assert any(isinstance(e, ui.spinner) for e in els)


# ── Holdings by account (2026-11-24) ─────────────────────────────────────────

def _group(account="Trading account", shares=1, options=1, other=0):
    return {
        "account": account, "market_value": "+$1,000.00", "day_pl": "+$5.00",
        "total_pl": "-$20.00",
        "shares_rows": [{"row_id": f"{account}:S{i}", "symbol": f"S{i}"}
                        for i in range(shares)],
        "option_rows": [{"row_id": f"{account}:opt:{i}", "underlying": "SPY",
                         "strategy": "Put Credit Spread"} for i in range(options)],
        "other_rows": [{"row_id": f"{account}:O{i}", "symbol": "/ES"}
                       for i in range(other)],
    }


def test_status_line_names_the_account_count_when_there_are_several():
    one = portfolio.status_line({"holdings_rows": [{}], "account_groups": [_group()]})
    assert one == "1 holding(s)"
    two = portfolio.status_line({"holdings_rows": [{}, {}],
                                 "account_groups": [_group(), _group("IRA")]})
    assert two == "2 holding(s) in 2 accounts"


def test_account_layout_ignores_numbers_and_sees_groups_come_and_go():
    a = portfolio.account_layout([_group()])
    b = dict(_group(), market_value="+$9.00")
    assert portfolio.account_layout([b]) == a          # a tick changes no layout
    assert portfolio.account_layout([_group(options=0)]) != a
    assert portfolio.account_layout([_group(), _group("IRA")]) != a
    assert portfolio.account_layout(None) == ()


def test_account_totals_colour_each_pl_by_its_sign():
    g = dict(_group(), day_pl_tone="pos", total_pl_tone="neg")
    assert portfolio.account_totals(g) == [
        ("Free Cash", "—", ""),
        ("Net Liquidity", "—", ""),
        ("Market value", "+$1,000.00", ""),
        ("Day P/L", "+$5.00", portfolio.TXT_UP),
        ("Unrealized P/L", "-$20.00", portfolio.TXT_DOWN),
    ]


def test_account_totals_lead_with_free_cash_and_net_liquidity():
    g = dict(_group(), free_cash="$5,000.00", net_liq="$6,000.00")
    assert portfolio.account_totals(g)[:2] == [
        ("Free Cash", "$5,000.00", ""), ("Net Liquidity", "$6,000.00", "")]


def test_stamp_rows_maps_tones_and_today_to_fixed_classes():
    rows = portfolio.stamp_rows([
        {"day_pl_tone": "pos", "total_pl_tone": "neg", "expires_today": True},
        {"day_pl_tone": "flat", "total_pl_tone": "weird"},
    ])
    assert rows[0]["_day_pl_class"] == portfolio.TXT_UP
    assert rows[0]["_total_pl_class"] == portfolio.TXT_DOWN
    assert rows[0]["_expiry_class"] == portfolio.EXPIRY_TODAY_CLASS
    assert _t.BADGE_WARN in portfolio.EXPIRY_TODAY_CLASS
    # flat, an unknown tone and no flag all colour nothing
    assert (rows[1]["_day_pl_class"], rows[1]["_total_pl_class"],
            rows[1]["_expiry_class"]) == ("", "", "")
    assert portfolio.stamp_rows(None) == []


def test_the_pl_and_expiry_slots_bind_a_class_never_a_style():
    for tpl in (portfolio._PL_SLOT.format(field="day_pl"), portfolio._EXPIRY_SLOT):
        assert ":class=\"props.row._" in tpl and "style" not in tpl
    assert "props.row._day_pl_class" in portfolio._PL_SLOT.format(field="day_pl")
    assert "{{ props.value }}" in portfolio._PL_SLOT.format(field="day_pl")


def test_the_option_columns_are_the_services_keys():
    # ``view_model.OPTION_COLUMNS`` / ``SHARE_COLUMNS`` (portfolio-analyzer's
    # own test pins those headers): the page's fields are the service's keys.
    from_service = ["name", "strikes", "expiry", "contracts", "price",
                    "trade_price", "total_pl", "total_pl_pct",
                    "day_pl", "verdict"]
    # ... then the page's own last column, the Rescue button
    assert [c["field"] for c in portfolio.OPTION_COLS] == from_service + ["rescue"]
    assert portfolio.OPTION_COLS[-2]["label"] == "Progress"
    # Shares ends in an empty column, under the Options table's Progress
    assert [c["field"] for c in portfolio.HOLDINGS_COLS] == [
        "symbol", "name", "quantity", "price", "trade_price",
        "total_pl", "total_pl_pct", "day_pl", "pad"]
    assert [c["label"] for c in portfolio.HOLDINGS_COLS] == [
        "Symbol", "Name", "Shares", "Current price", "Trade Price",
        "Unrealized P/L $", "Unrealized P/L %", "Day P/L", ""]


def _render_with(monkeypatch, payload):
    import bus_client
    monkeypatch.setattr(bus_client, "read_version", lambda view: 1)
    monkeypatch.setattr(bus_client, "read", lambda view: payload)
    return _render()


def test_each_account_is_a_card_with_its_shares_and_options_tables(monkeypatch):
    els = _render_with(monkeypatch, {
        "holdings_rows": [{}, {}],
        "account_groups": [_group("Trading account"),
                           _group("IRA", shares=2, options=0, other=1)],
    })
    texts = [e.text for e in els if isinstance(e, ui.label)]
    assert "Trading account" in texts and "IRA" in texts
    assert texts.count("Shares") == 2
    assert texts.count("Options") == 1                  # the IRA holds none
    assert texts.count("Other") == 1
    tables = [e for e in els if isinstance(e, ui.table)]
    # 2 + 2 account tables, plus Sectors and Performance
    assert len(tables) == 6
    option_tbl = next(t for t in tables if any(
        r.get("strategy") == "Put Credit Spread" for r in t.rows))
    assert [c["name"] for c in option_tbl._props["columns"]] == [
        c["name"] for c in portfolio.OPTION_COLS]
    # the P/L cells are coloured and the expiration can be highlighted
    assert {"body-cell-day_pl", "body-cell-total_pl", "body-cell-expiry",
            "body-cell-strikes", "body-cell-verdict"} <= set(option_tbl.slots)
    shares_tbl = next(t for t in tables if any(r.get("symbol") == "S0" for r in t.rows))
    assert {"body-cell-day_pl", "body-cell-total_pl"} <= set(shares_tbl.slots)
    assert not {"body-cell-expiry", "body-cell-strikes",
                "body-cell-verdict"} & set(shares_tbl.slots)
    assert all("_day_pl_class" in r for r in option_tbl.rows)


def test_no_accounts_says_so_instead_of_an_empty_table(monkeypatch):
    els = _render_with(monkeypatch, {"holdings_rows": [], "account_groups": []})
    assert "No positions." in [e.text for e in els if isinstance(e, ui.label)]


def test_a_coloured_total_carries_one_colour_class_only(monkeypatch):
    """Two ``text-[...]`` colours on one label resolve by stylesheet order; in
    the harness the plain label colour won and every total read white."""
    g = dict(_group(), day_pl_tone="pos", total_pl_tone="neg")
    els = _render_with(monkeypatch, {"holdings_rows": [{}], "account_groups": [g]})
    by_text = {e.text: e for e in els if isinstance(e, ui.label)}
    assert portfolio.TXT_UP in by_text["+$5.00"].classes
    assert _t.LABEL not in by_text["+$5.00"].classes
    assert portfolio.TXT_DOWN in by_text["-$20.00"].classes
    assert _t.LABEL in by_text["+$1,000.00"].classes



def test_pl_percent_is_coloured_by_its_sign():
    row = portfolio.stamp_rows([{"total_pl_pct_tone": "neg"}])[0]
    assert row["_total_pl_pct_class"] == portfolio.TXT_DOWN
    assert set(portfolio.TONED_FIELDS) == {"total_pl", "total_pl_pct", "day_pl"}


def test_there_is_no_change_percent_column():
    """Dropped 2026-12-19 (the operator): it was the day's move in the PRICE,
    which on a short position reads the wrong way round, and Day P/L says
    the day in money."""
    for cols in (portfolio.HOLDINGS_COLS, portfolio.OPTION_COLS):
        assert "change_pct" not in [c["field"] for c in cols]
        assert "Change %" not in [c["label"] for c in cols]


def test_the_shares_and_options_columns_line_up():
    shares = portfolio.COLUMN_WIDTHS["HOLDINGS"]
    options = portfolio.COLUMN_WIDTHS["OPTION"]
    assert sum(shares.values()) == 100 and sum(options.values()) == 100
    # every column has a width, and a class for it
    assert set(shares) == {c["name"] for c in portfolio.HOLDINGS_COLS}
    assert set(options) == {c["name"] for c in portfolio.OPTION_COLS}
    assert set(shares.values()) | set(options.values()) <= set(portfolio._W)
    # the five shared figure columns end at the same place: their widths match
    tail = [c["name"] for c in portfolio.OPTION_COLS][-7:-2]
    assert tail == [c["name"] for c in portfolio.HOLDINGS_COLS][-6:-1]
    assert [shares[k] for k in tail] == [options[k] for k in tail]
    # and after them, the empty Shares column is as wide as Progress and the
    # Rescue button together
    assert shares["pad"] == options["verdict"] + options["rescue"]
    # and they start at the same place
    assert shares["symbol"] + shares["name"] + shares["quantity"] == (
        options["name"] + options["strikes"] + options["expiry"] + options["contracts"])
    # and Shares sits over Contracts
    assert shares["quantity"] == options["contracts"]
    cols, _num = portfolio._table_spec("OPTION")
    assert cols[0]["headerClasses"] == portfolio._W[options["name"]]
    assert "table-fixed" in portfolio.ACCOUNT_TABLE_CLASS


# ── Trade progress (services/portfolio_svc/progress.py) ──────────────────────

def test_progress_is_the_options_tables_last_column_not_a_table_of_its_own():
    keys = [key for key, _title, _spec in portfolio.ACCOUNT_TABLES]
    assert keys == ["shares_rows", "option_rows", "other_rows"]
    assert "Trade progress" not in _src()
    cols, _numeric = portfolio._table_spec("OPTION")
    # last but for the Rescue button
    assert cols[-2]["name"] == "verdict" and cols[-3]["name"] == "day_pl"


def test_where_a_trade_stands_is_the_verdicts_hover_text():
    tpl = portfolio._VERDICT_SLOT
    assert "<q-tooltip" in tpl and "props.row.verdict_detail" in tpl
    assert 'v-if="props.row.verdict_detail"' in tpl          # no empty tooltip
    assert ":class=\"props.row._verdict_class\"" in tpl and "style" not in tpl


def test_the_amber_mark_names_its_warning_on_hover():
    tpl = portfolio._VERDICT_SLOT
    mark = tpl[tpl.index("props.row.coming_tone === 'warn'"):]
    assert "&#9888;" in mark and "props.row.coming_warn" in mark
    assert 'v-if="props.row.coming_warn"' in mark            # no empty tooltip


def test_the_short_strike_is_red_and_the_long_strike_green_with_no_words():
    tpl = portfolio._STRIKES_SLOT
    short = tpl[tpl.index("strike_short"):tpl.index("</span>")]
    assert portfolio.TXT_DOWN in tpl.split("props.row.strike_short }}")[0]
    long_part = tpl.split("props.row.strike_long }}")[0].rsplit("<span", 1)[1]
    assert portfolio.TXT_UP in long_part and portfolio.TXT_DOWN not in long_part
    assert "Short" not in tpl and "Long" not in tpl and "style" not in tpl
    assert short


def test_a_verdicts_tone_becomes_a_fixed_class():
    rows = portfolio.stamp_rows([{"verdict_tone": "pos"}, {"verdict_tone": "neg"},
                                 {"verdict_tone": "warn"}, {"verdict_tone": "flat"}, {}])
    assert [r["_verdict_class"] for r in rows] == [
        portfolio.VERDICT_CLASS["pos"], portfolio.VERDICT_CLASS["neg"],
        portfolio.VERDICT_CLASS["warn"], portfolio.VERDICT_CLASS["flat"], ""]
    assert portfolio.TXT_UP in portfolio.VERDICT_CLASS["pos"]
    assert portfolio.TXT_DOWN in portfolio.VERDICT_CLASS["neg"]


def test_every_tone_the_service_sends_has_a_class():
    import pathlib
    import re
    src = (pathlib.Path(__file__).resolve().parents[2] / "services" / "portfolio_svc"
           / "progress.py").read_text(encoding="utf-8")
    block = src[src.index("VERDICTS = {"):src.index("}", src.index("VERDICTS = {"))]
    tones = set(re.findall(r': "(\w+)"', block))
    assert tones and tones <= set(portfolio.VERDICT_CLASS)


def test_every_numeric_column_sorts_on_its_number_not_its_text():
    """The service sends each figure as text ("+$120.50", "-$50.00"), which
    Quasar would sort by its characters."""
    for cols, numeric in ((portfolio.HOLDINGS_COLS, portfolio.HOLDINGS_NUMERIC),
                          (portfolio.OPTION_COLS, portfolio.OPTION_NUMERIC),
                          (portfolio.SECTOR_COLS, portfolio.SECTOR_NUMERIC),
                          (portfolio.PERF_COLS, portfolio.PERF_NUMERIC)):
        for col in portfolio.numeric_sorted(cols, numeric):
            assert (col.get(":sort") == portfolio.NUMERIC_SORT) == (
                col["name"] in numeric), col["name"]
    assert ":sort" not in portfolio.HOLDINGS_COLS[0]      # the source is untouched

# ── the Rescue button on an at-risk trade (2026-12-01) ───────────────────────

_SPEC = {"symbol": "NVDA", "strategy": "PCS", "short_strike": 170.0,
         "long_strike": 165.0, "expiration": "2026-12-18", "quantity": 2,
         "entry_credit": 1.00}


def test_the_rescue_button_is_the_options_tables_last_column():
    cols, _numeric = portfolio._table_spec("OPTION")
    assert cols[-1]["name"] == "rescue" and cols[-1]["label"] == ""
    assert "rescue" not in {c["name"] for c in portfolio.HOLDINGS_COLS}


def test_the_button_shows_only_on_a_row_the_service_gave_a_spec():
    tpl = portfolio._RESCUE_SLOT
    assert '<q-btn v-if="props.row.rescue_spec"' in tpl
    assert 'label="Rescue"' in tpl and "style" not in tpl
    assert "$parent.$emit('rescue', props.row)" in tpl
    # Rescue is the faded red (the kit's ghost danger), Review the plain one
    rescue_btn = tpl[tpl.index('label="Rescue"'):]
    assert kit.button_classes("danger") in rescue_btn.split("</q-btn>")[0]
    review_btn = tpl[tpl.index('label="Review"'):]
    assert kit.button_classes("secondary") in review_btn.split("</q-btn>")[0]


_CHANCES = {"chances": {"assign": 41, "stop": 35, "target": 72}, "chance_top": "target"}


def test_the_review_button_is_a_thermometer_of_the_largest_chance():
    (row,) = portfolio.stamp_rows([dict(_CHANCES, review_spec=_SPEC)])
    assert row["_chance_text"] == "72% Target" and row["_chance_value"] == 0.72
    assert portfolio.TXT_UP in row["_chance_class"]
    assert row["_chance_tip"].splitlines()[:3] == [
        "Assignment risk: 41%", "Chance the stop is reached first: 35%",
        "Chance the target is reached first: 72%"]
    tpl = portfolio._RESCUE_SLOT
    meter = tpl[tpl.index("props.row._chance_text"):].split("</q-btn>")[0]
    assert "<q-linear-progress" in meter and "$emit('review', props.row)" in meter
    assert 'v-if="props.row.review_spec && props.row._chance_text"' in tpl


def test_each_chance_has_its_own_colour_and_assignment_is_blue():
    from pages.options import theme
    assert theme.THEME["palette"]["primary"] in portfolio.CHANCES["assign"][2]
    assert portfolio.TXT_DOWN in portfolio.CHANCES["stop"][2]
    assert portfolio.TXT_UP in portfolio.CHANCES["target"][2]


def test_a_row_with_no_chances_keeps_the_plain_review_button():
    for row in ({}, {"chances": None}, {"chances": {}, "chance_top": None}):
        assert portfolio.chance_stamps(row) == {}
    assert 'v-else-if="props.row.review_spec"' in portfolio._RESCUE_SLOT


def test_no_assignment_chance_says_it_does_not_apply():
    row = {"chances": {"assign": None, "stop": 60, "target": 20}, "chance_top": "stop"}
    assert "Assignment risk: does not apply" in portfolio.chance_stamps(row)["_chance_tip"]


def test_a_rescue_click_sends_the_rows_own_spec_to_the_portfolio_slot():
    assert portfolio.rescue_request({"rescue_spec": _SPEC}) == {
        "type": "rescue_adhoc", "args": {"spec": _SPEC, "slot": "portfolio"}}
    assert portfolio.RESCUE_VIEW == "options:rescue:portfolio"
    for row in (None, {}, {"rescue_spec": None}, {"rescue_spec": {}},
                {"rescue_spec": "NVDA"}, "NVDA"):
        assert portfolio.rescue_request(row) is None


def test_an_older_trades_menu_is_not_the_answer():
    assert portfolio.rescue_answers({"symbol": "nvda", "strategy": "PCS"}, _SPEC)
    assert not portfolio.rescue_answers({"symbol": "SPY", "strategy": "PCS"}, _SPEC)
    assert not portfolio.rescue_answers({"symbol": "NVDA", "strategy": "CCS"}, _SPEC)
    assert not portfolio.rescue_answers({}, _SPEC)
    assert not portfolio.rescue_answers(None, _SPEC)
    # an error names no trade: it answers the click that is waiting
    assert portfolio.rescue_answers({"error": "no chain"}, _SPEC)


class _Click:
    def __init__(self, args):
        self.args = args


def _rescue_page(monkeypatch, advisory):
    """The page with one at-risk option row, its Rescue button clicked, and
    ``advisory`` published as the answer. Returns (every element built since,
    the cards drawn after the render included; the commands sent)."""
    import bus_client
    before = set(ui.context.client.elements)
    row = {"row_id": "a0:opt:0", "name": "NVDA Put Credit Spread",
           "strategy": "Put Credit Spread", "rescue_spec": _SPEC,
           "rescue_title": "NVDA Put Credit Spread 170.00 / 165.00 · 2026-12-18"}
    group = dict(_group(options=0), option_rows=[row])
    views = {portfolio.VIEW: {"account_groups": [group]}}
    vers = {portfolio.VIEW: 1, portfolio.RESCUE_VIEW: 4}
    sent, timers = [], []
    monkeypatch.setattr(bus_client, "read_version", lambda view: vers.get(view))
    monkeypatch.setattr(bus_client, "read", lambda view: views.get(view))
    monkeypatch.setattr(bus_client, "request",
                        lambda domain, command: sent.append((domain, command)))
    real_timer = ui.timer

    def _timer(sec, fn, **kw):
        timers.append(fn)
        return real_timer(sec, fn, **kw)

    monkeypatch.setattr(ui, "timer", _timer)
    els = _render()
    table = next(t for t in els if isinstance(t, ui.table) and t.rows == [row])
    (listener,) = [l for l in table._event_listeners.values()
                   if l.type == portfolio.RESCUE_EVENT]
    listener.handler(_Click(row))
    # the answer lands on the dialog's own key, one version on
    views[portfolio.RESCUE_VIEW] = advisory
    vers[portfolio.RESCUE_VIEW] = 5
    for tick in timers:
        if not inspect.iscoroutinefunction(tick):       # the header's own poll
            tick()
    return [e for i, e in ui.context.client.elements.items() if i not in before], sent


def _labels(els):
    return [e.text for e in els if isinstance(e, ui.label)]


_ADVISORY = {
    "symbol": "NVDA", "strategy": "PCS", "state": "tested", "heat": 72,
    "candidates": [
        {"action": "close", "label": "Close now", "apply_kind": "advisory",
         "gross_cash": -470.0, "commission": 2.6, "net_cash": -472.6,
         "est_fill_legs": []},
        {"action": "futures_hedge", "label": "Hedge with futures",
         "apply_kind": "advisory", "est_fill_legs": []},
    ]}


def test_the_dialog_names_the_trade_and_lists_the_menu_with_copy_buttons(monkeypatch):
    els, sent = _rescue_page(monkeypatch, _ADVISORY)
    assert sent == [("options", {"type": "rescue_adhoc",
                                 "args": {"spec": _SPEC, "slot": "portfolio"}})]
    texts = _labels(els)
    assert "Rescue: NVDA Put Credit Spread 170.00 / 165.00 · 2026-12-18" in texts
    assert portfolio.RESCUE_NOTE in texts
    assert "Close now" in texts and "Hedge with futures" in texts
    buttons = [e for e in els if isinstance(e, ui.button)]
    copies = [b for b in buttons if b.text.startswith("Copy")]
    # the close is an order; the hedge is an idea and has nothing to copy
    assert [b.text for b in copies] == ["Copy order"]
    # nothing here applies anything: these are real positions
    assert not [b for b in buttons if b.text == "Apply"]


def test_the_dialog_says_what_doing_nothing_and_each_choice_can_make_or_lose(monkeypatch):
    hold = {"expiry": "2026-12-18", "locked": None, "worst": -800.0, "best": 200.0,
            "loss_unlimited": False, "gain_unlimited": False,
            "chance_profit": 0.4126, "chance_beats_close": 0.61}
    locked = {"expiry": None, "locked": -272.6, "worst": -272.6, "best": -272.6}
    adv = dict(_ADVISORY, hold=hold, candidates=[
        dict(_ADVISORY["candidates"][0], outcome=locked), _ADVISORY["candidates"][1]])
    els, _sent = _rescue_page(monkeypatch, adv)
    texts = _labels(els)
    assert portfolio.RESCUE_HOLD_TITLE in texts
    at = texts.index(portfolio.RESCUE_HOLD_TITLE)
    assert texts[at + 1:at + 9] == [
        "Worst case:", "-$800.00", "Best case:", "+$200.00",
        "Chance of profit:", "41.26%", "Chance it beats closing now:", "61.00%"]
    assert "Locks in:" in texts and "-$272.60" in texts
    # a menu with no hold reading draws no "If you do nothing" line
    els, _sent = _rescue_page(monkeypatch, _ADVISORY)
    assert portfolio.RESCUE_HOLD_TITLE not in _labels(els)


def test_the_dialog_gives_the_condor_or_butterfly_verdict_above_the_cards(monkeypatch):
    from pages.options import rescue
    adv = dict(_ADVISORY, verdict={"headline": "The condor fits better.",
                                   "reasons": ["The market read agrees."]})
    els, _sent = _rescue_page(monkeypatch, adv)
    texts = _labels(els)
    at = texts.index(rescue.VERDICT_TITLE)
    assert texts[at + 1:at + 4] == ["The condor fits better.", "• The market read agrees.",
                                    rescue.VERDICT_NOTE]
    assert at < texts.index("Close now")
    els, _sent = _rescue_page(monkeypatch, _ADVISORY)
    assert rescue.VERDICT_TITLE not in _labels(els)


def test_an_error_or_an_empty_menu_says_so(monkeypatch):
    els, _sent = _rescue_page(monkeypatch, {"error": "No chain for NVDA."})
    assert "No chain for NVDA." in _labels(els)
    els, _sent = _rescue_page(monkeypatch, {"symbol": "NVDA", "strategy": "PCS",
                                            "candidates": []})
    assert portfolio.RESCUE_EMPTY_TEXT in _labels(els)


def test_another_trades_menu_on_the_key_is_not_painted(monkeypatch):
    other = dict(_ADVISORY, symbol="SPY")
    els, _sent = _rescue_page(monkeypatch, other)
    assert "Close now" not in _labels(els)
    els, _sent = _rescue_page(monkeypatch, _ADVISORY)              # the partner
    assert "Close now" in _labels(els)


def test_a_butterfly_or_condor_row_draws_every_strike_in_its_own_colour():
    tpl = portfolio._STRIKES_SLOT
    assert 'v-for="(part, i) in props.row.strike_parts"' in tpl
    assert f"part.short ? '{portfolio.TXT_DOWN}' : '{portfolio.TXT_UP}'" in tpl
    assert "{{ part.text }}" in tpl and "style" not in tpl
    # the two-strike halves and the plain text are still there for other rows
    assert "props.row.strike_short" in tpl and "props.row.strike_long" in tpl
    assert ("!props.row.strike_parts && !props.row.strike_short && "
            "!props.row.strike_long") in tpl


# ── the Review button on every trade (2026-12-02) ────────────────────────────

_REVIEW_SPEC = dict(_SPEC, title="NVDA Put Credit Spread 170.00 / 165.00 · 2026-12-18",
                    verdict="On track", verdict_detail="Now 0.30.")


def test_review_is_in_the_last_column_on_every_row_with_a_spec():
    tpl = portfolio._RESCUE_SLOT
    assert 'v-else-if="props.row.review_spec"' in tpl and 'label="Review"' in tpl
    assert "$parent.$emit('review', props.row)" in tpl
    # side by side, Review first and Rescue at the far right of the cell
    assert tpl.index('label="Review"') < tpl.index('label="Rescue"')
    assert "flex-row" in tpl and "flex-nowrap" in tpl and "justify-between" in tpl
    assert "flex-col" not in tpl
    assert "style" not in tpl


def test_the_last_column_is_wide_enough_for_three_buttons():
    # Exits, the Review thermometer and Rescue side by side: 17% of 1260 px is 214 px
    assert portfolio.COLUMN_WIDTHS["OPTION"]["rescue"] >= 17
    assert "min-w-[1260px]" in portfolio.ACCOUNT_TABLE_CLASS
    assert "min-w-[92px]" in portfolio.METER_BUTTON


def test_exits_shows_only_on_a_row_with_an_exits_spec():
    tpl = portfolio._RESCUE_SLOT
    assert 'v-if="props.row.exits_spec"' in tpl and 'label="Exits"' in tpl
    assert "$parent.$emit('exits', props.row)" in tpl
    assert tpl.index('label="Exits"') < tpl.index('label="Review"')


def test_the_exits_lines_say_what_is_missing_and_what_prices_it():
    spec = {"missing": ["limit", "stop"], "debit": False}
    lack, source = portfolio.exits_lines(spec, 1.23, "fill")
    assert lack == ("Schwab holds no working stop and no take-profit for this trade. "
                    "Opened at 1.23 credit.")
    assert source == portfolio.EXITS_FILL_TEXT
    lack, source = portfolio.exits_lines({"missing": ["stop"], "debit": True}, 2.0, "position")
    assert lack == "Schwab holds no working stop for this trade. Opened at 2.00 debit."
    assert source == portfolio.EXITS_POSITION_TEXT


def test_a_review_click_sends_the_spec_and_its_own_request_id():
    assert portfolio.review_request({"review_spec": _REVIEW_SPEC}, "r9") == {
        "type": "trade_review", "args": {"spec": _REVIEW_SPEC, "request_id": "r9"}}
    for row in (None, {}, {"review_spec": None}, {"review_spec": {}}, "NVDA"):
        assert portfolio.review_request(row, "r9") is None
    assert portfolio.REVIEW_VIEW == "options:trade_review"


def test_only_the_clicks_own_answer_is_painted():
    assert portfolio.review_answers({"request_id": "r9"}, "r9")
    assert not portfolio.review_answers({"request_id": "r8"}, "r9")
    assert not portfolio.review_answers({"request_id": None}, None)
    assert not portfolio.review_answers(None, "r9")


_MOVES = [
    {"id": "M1", "action": "roll_in", "label": "Roll up 1 width for more credit",
     "apply_kind": "advisory", "gross_cash": 80.0, "commission": 2.6, "net_cash": 77.4,
     "est_fill_legs": [
         {"side": "BUY", "right": "PUT", "strike": 170.0, "expiry": "2026-12-18", "qty": 2, "price": 0.4},
         {"side": "SELL", "right": "PUT", "strike": 165.0, "expiry": "2026-12-18", "qty": 2, "price": 0.1},
         {"side": "SELL", "right": "PUT", "strike": 175.0, "expiry": "2026-12-18", "qty": 2, "price": 1.1},
         {"side": "BUY", "right": "PUT", "strike": 170.0, "expiry": "2026-12-18", "qty": 2, "price": 0.4}]},
    {"id": "M2", "action": "close", "label": "Close now and keep the gain",
     "apply_kind": "advisory", "gross_cash": -60.0, "commission": 2.6,
     "net_cash": -62.6, "est_fill_legs": []},
]
_ANSWER = {"request_id": "rid", "symbol": "NVDA", "ok": True, "note": None,
           "read": "Working well.", "watch": "The put wall.",
           "picks": [{"move": "M1", "why": "Collects more above the wall."},
                     {"move": "M7", "why": "Not on the menu."}],
           "moves": _MOVES, "facts": ["Open profit 140.00 dollars.", "M1: Roll up."]}


def test_the_sections_resolve_picks_to_moves_and_keep_the_rest():
    parts = portfolio.review_sections(_ANSWER)
    assert [(why, m["id"]) for why, m in parts["picks"]] == [
        ("Collects more above the wall.", "M1")]
    assert [m["id"] for m in parts["others"]] == ["M2"]
    assert parts["others_title"] == "Every other move (1)"
    assert parts["facts_title"] == "What Claude was given (2)"
    held = portfolio.review_sections(dict(_ANSWER, ok=False, note="Withheld."))
    assert held["picks"] == [] and held["read"] == "" and held["note"] == "Withheld."
    assert held["others_title"] == "The moves (2)"
    assert parts["session"] == ""


def test_a_closed_market_note_shows_whether_or_not_claude_answered():
    note = "The market is closed: these prices are the last close."
    for ok in (True, False):
        parts = portfolio.review_sections(dict(_ANSWER, ok=ok, session_note=note))
        assert parts["session"] == note


def _review_clicked(monkeypatch, **extra):
    """The Portfolio page with one Review click made. Returns ``(views, tick,
    new_elements, sent)``: set ``views[REVIEW_VIEW]`` and call ``tick()`` to run
    every page timer once."""
    import bus_client
    from types import SimpleNamespace
    before = set(ui.context.client.elements)
    row = {"row_id": "a0:opt:0", "name": "NVDA Put Credit Spread",
           "strategy": "Put Credit Spread", "review_spec": _REVIEW_SPEC, **extra}
    group = dict(_group(options=0), option_rows=[row])
    views = {portfolio.VIEW: {"account_groups": [group]}}
    sent, timers = [], []
    # The page's OWN name for the module, never ``uuid.uuid4`` itself: NiceGUI
    # ids every event listener with it, and one fixed id lets the table's last
    # listener overwrite the others.
    monkeypatch.setattr(portfolio, "uuid",
                        SimpleNamespace(uuid4=lambda: SimpleNamespace(hex="rid")))
    monkeypatch.setattr(bus_client, "read_version", lambda view: 1)
    monkeypatch.setattr(bus_client, "read", lambda view: views.get(view))
    monkeypatch.setattr(bus_client, "request",
                        lambda domain, command: sent.append((domain, command)))
    real_timer = ui.timer

    def _timer(sec, fn, **kw):
        timers.append(fn)
        return real_timer(sec, fn, **kw)

    monkeypatch.setattr(ui, "timer", _timer)
    els = _render()
    table = next(t for t in els if isinstance(t, ui.table) and t.rows == [row])
    (listener,) = [l for l in table._event_listeners.values()
                   if l.type == portfolio.REVIEW_EVENT]
    listener.handler(_Click(row))

    def tick():
        for fn in timers:
            if not inspect.iscoroutinefunction(fn):
                fn()

    def new():
        return [e for i, e in ui.context.client.elements.items() if i not in before]
    return views, tick, new, sent


def test_an_answer_that_lands_after_the_version_moved_is_still_painted(monkeypatch):
    # ``cache_set`` moves ``:ver`` before the payload lands: a tick can see the
    # new version beside the OLDER answer. The next tick must still look.
    views, tick, new, _sent = _review_clicked(monkeypatch)
    views[portfolio.REVIEW_VIEW] = dict(_ANSWER, request_id="older")
    tick()
    assert "Working well." not in _labels(new())
    views[portfolio.REVIEW_VIEW] = _ANSWER
    tick()
    assert "Working well." in _labels(new())


def test_a_review_that_never_answers_says_so_instead_of_an_empty_dialog(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(portfolio, "_clock", lambda: now[0])
    views, tick, new, _sent = _review_clicked(monkeypatch)
    views[portfolio.REVIEW_VIEW] = dict(_ANSWER, request_id="older")
    now[0] += portfolio.REVIEW_WAIT_SEC - 1
    tick()
    assert portfolio.REVIEW_LATE_TEXT not in _labels(new())
    now[0] += 1
    tick()
    assert portfolio.REVIEW_LATE_TEXT in _labels(new())
    views[portfolio.REVIEW_VIEW] = _ANSWER      # too late: the page stopped waiting
    tick()
    assert "Working well." not in _labels(new())


def test_an_answer_that_cannot_be_drawn_says_so(monkeypatch):
    def _boom(answer):
        raise ValueError("bad answer")
    monkeypatch.setattr(portfolio, "review_sections", _boom)
    views, tick, new, _sent = _review_clicked(monkeypatch)
    views[portfolio.REVIEW_VIEW] = _ANSWER
    tick()
    assert portfolio.REVIEW_FAILED_TEXT in _labels(new())


def _review_page(monkeypatch, answer):
    views, tick, new, sent = _review_clicked(monkeypatch)
    views[portfolio.REVIEW_VIEW] = answer
    tick()
    return new(), sent


def test_the_review_dialog_shows_the_read_the_picks_and_copy_buttons(monkeypatch):
    els, sent = _review_page(monkeypatch, _ANSWER)
    assert sent == [("options", {"type": "trade_review",
                                 "args": {"spec": _REVIEW_SPEC, "request_id": "rid"}})]
    texts = _labels(els)
    assert "Review: NVDA Put Credit Spread 170.00 / 165.00 · 2026-12-18" in texts
    assert portfolio.REVIEW_NOTE in texts
    assert "Working well." in texts and "The put wall." in texts
    assert "M1: Collects more above the wall." in texts
    assert "M1 · Roll up 1 width for more credit" in texts
    assert "M2 · Close now and keep the gain" in texts
    assert "Open profit 140.00 dollars." in texts
    copies = [e.text for e in els if isinstance(e, ui.button) and e.text.startswith("Copy")]
    assert copies == ["Copy close", "Copy open", "Copy order"]
    assert not [e for e in els if isinstance(e, ui.button) and e.text == "Apply"]


def test_the_review_dialog_shows_all_three_chances_before_and_after_claude(monkeypatch):
    views, tick, new, _sent = _review_clicked(
        monkeypatch, chances={"assign": None, "stop": 35, "target": 72}, chance_top="target")
    names = [name for _word, name, _cls in portfolio.CHANCES.values()]

    def shown():
        texts = _labels(new())
        assert portfolio.CHANCES_TITLE in texts and set(names) <= set(texts)
        assert "35%" in texts and "72%" in texts
        assert portfolio.CHANCE_NO_ASSIGN_TEXT in texts
        return texts
    assert "Working well." not in shown()
    views[portfolio.REVIEW_VIEW] = _ANSWER
    tick()
    assert "Working well." in shown()


def test_the_review_dialog_says_when_there_are_no_chances(monkeypatch):
    _views, _tick, new, _sent = _review_clicked(monkeypatch)
    assert portfolio.CHANCES_EMPTY_TEXT in _labels(new())


def test_a_withheld_review_says_why_and_still_lists_the_moves(monkeypatch):
    els, _sent = _review_page(monkeypatch, dict(_ANSWER, ok=False, picks=[], read="",
                                                note="Claude's read was withheld."))
    texts = _labels(els)
    assert "Claude's read was withheld." in texts
    assert portfolio.REVIEW_READ_TITLE not in texts
    assert "M1 · Roll up 1 width for more credit" in texts


def test_an_older_clicks_review_is_not_painted(monkeypatch):
    els, _sent = _review_page(monkeypatch, dict(_ANSWER, request_id="older"))
    assert "Working well." not in _labels(els)


# --- a table's sort survives a rebuild (2026-12-02) --------------------------
# The operator sorted Options by Day P/L; a refresh brought the default order
# back. NiceGUI keeps a table's sort on the element, so it was lost whenever
# the table was built again (a page reload, or the cards rebuilt when an
# account's tables change). It is now kept in app_settings, per table.

def test_each_table_has_its_own_sort_key():
    assert portfolio.sort_key("OPTION", "Trading account") == "OPTION:Trading account"
    assert portfolio.sort_key("OPTION", "Roth IRA") != portfolio.sort_key(
        "HOLDINGS", "Roth IRA")
    assert portfolio.sort_key("sectors") == "sectors"


def test_a_saved_sort_is_the_tables_pagination():
    saved = {"OPTION:A": {"sortBy": "day_pl", "descending": True}}
    assert portfolio.saved_pagination(saved, "OPTION:A") == {
        "rowsPerPage": 0, "sortBy": "day_pl", "descending": True}
    # nothing saved, or something unreadable: the table's own default
    assert portfolio.saved_pagination(saved, "OPTION:B") is None
    assert portfolio.saved_pagination(None, "OPTION:A") is None
    for bad in ({"sortBy": 3}, {"sortBy": ""}, "day_pl", {"descending": True}):
        assert portfolio.saved_pagination({"OPTION:A": bad}, "OPTION:A") is None


def test_a_sort_click_is_remembered_and_clearing_it_forgets():
    saved = {"sectors": {"sortBy": "weight", "descending": False}}
    out = portfolio.remember_sort(saved, "OPTION:A",
                                  {"sortBy": "day_pl", "descending": True,
                                   "page": 1, "rowsPerPage": 0})
    assert out == {"sectors": {"sortBy": "weight", "descending": False},
                   "OPTION:A": {"sortBy": "day_pl", "descending": True}}
    assert saved == {"sectors": {"sortBy": "weight", "descending": False}}  # a copy
    # Quasar's third click clears the sort: the default order comes back
    assert portfolio.remember_sort(out, "OPTION:A", {"sortBy": None}) == {
        "sectors": {"sortBy": "weight", "descending": False}}
    # the same sort again is no change (no write)
    assert portfolio.remember_sort(out, "OPTION:A",
                                   {"sortBy": "day_pl", "descending": True}) is None


def test_the_sort_store_ships_empty():
    import app_settings
    assert app_settings.DEFAULTS["portfolio_sort"] == {}
