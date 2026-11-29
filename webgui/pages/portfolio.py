"""Portfolio page (Tier-3 reader) — sector breakdown, vs-sector perf, live P&L.

This page holds **no engine call**. The model build (sector breakdown, the four
sector comparisons, per-symbol baselines), the live quote stream, and all display
formatting live in ``services/portfolio_svc``; the page reads the cached
``PortfolioModel`` (already-formatted display rows) and renders three tabs —
Holdings / Sectors / Performance — plus a per-position suggestion detail pane.

**Holdings is by account** (2026-11-24): one card per linked Schwab account,
named by its alias, each with a Shares table and an Options table, and a
vertical spread is ONE options row (the pairing is the service's,
``portfolio-analyzer/src/grouping.py``). Sectors and Performance stay
whole-book, keyed by symbol.

* **Refresh** → ``{"type":"refresh"}`` on ``cmd:portfolio`` — the service
  rebuilds the model and restarts the stream on the fresh holdings.

A version-poll on ``portfolio:positions`` repaints from the cache (the service
re-publishes on each throttled stream tick, so P&L updates live); the state
persists across navigation (single-user). The pure display builders
(``proxy_status``/``stream_status``/``suggestion_text``/``status_line``) are
unit-tested.
"""
import bus_client
import page_help as _page_help
from nicegui import ui

from pages import ui_kit as kit
from pages.ui_guard import guard
from pages.options import theme as _t

VIEW = "portfolio:positions"

# The proxy up/down and stream live/manual indicators are a STATE reading, not
# P&L — so they take the app's semantic state colours rather than a palette of
# this page's own. Held as BOTH the hex and the matching Tailwind class because
# ``proxy_status``/``stream_status`` return a colour and ``*_status_class`` maps
# it back by comparing against the same constant; building both halves from one
# value is what stops the two drifting.
UP_COLOR = _t.THEME["semantic"]["positive"]
DOWN_COLOR = _t.THEME["semantic"]["negative"]
MUTED_COLOR = _t.THEME["palette"]["muted"]

TXT_UP = _t.TXT_POS
TXT_DOWN = _t.TXT_NEG
TXT_MUTED = _t.MUTED
# Full set to strip on a reactive (in-place) recolor so classes don't stack.
STATUS_TEXT_CLASSES = f"{TXT_UP} {TXT_DOWN} {TXT_MUTED}"

# NiceGUI table columns. The service formats every cell to a display string via
# portfolio-analyzer's ``view_model`` (HOLDINGS/SECTOR/PERFORMANCE_COLUMNS), so
# these only map row keys → labels; the page does no further formatting.
# The Shares (and Other) table under each account (``view_model.SHARE_COLUMNS``).
HOLDINGS_COLS = [
    {"name": "symbol", "label": "Symbol", "field": "symbol", "align": "left"},
    {"name": "name", "label": "Name", "field": "name", "align": "left"},
    {"name": "quantity", "label": "Shares", "field": "quantity"},
    {"name": "price", "label": "Current price", "field": "price"},
    {"name": "change_pct", "label": "Change %", "field": "change_pct"},
    {"name": "trade_price", "label": "Trade Price", "field": "trade_price"},
    {"name": "total_pl", "label": "Unrealized P/L $", "field": "total_pl"},
    {"name": "total_pl_pct", "label": "Unrealized P/L %", "field": "total_pl_pct"},
    {"name": "day_pl", "label": "Day P/L", "field": "day_pl"},
]

# The Options table under each account (``view_model.OPTION_COLUMNS``). One row
# per option position, and a vertical spread - a long and a short leg of one
# underlying, expiration and right - is ONE row.
OPTION_COLS = [
    {"name": "name", "label": "Name", "field": "name", "align": "left"},
    {"name": "strikes", "label": "Strikes", "field": "strikes", "align": "left"},
    {"name": "expiry", "label": "Expiration", "field": "expiry", "align": "left"},
    {"name": "contracts", "label": "Contracts", "field": "contracts"},
    {"name": "price", "label": "Current price", "field": "price"},
    {"name": "change_pct", "label": "Change %", "field": "change_pct"},
    {"name": "trade_price", "label": "Trade Price", "field": "trade_price"},
    {"name": "total_pl", "label": "Unrealized P/L $", "field": "total_pl"},
    {"name": "total_pl_pct", "label": "Unrealized P/L %", "field": "total_pl_pct"},
    {"name": "day_pl", "label": "Day P/L", "field": "day_pl"},
]

# Trade progress under each account's Options (``portfolio_svc/progress.py``):
# one row per open option trade, a verdict from a fixed set and a sentence.
PROGRESS_COLS = [
    {"name": "trade", "label": "Trade", "field": "trade", "align": "left"},
    {"name": "verdict", "label": "Progress", "field": "verdict", "align": "left"},
    {"name": "detail", "label": "Where it stands", "field": "detail", "align": "left"},
    {"name": "coming", "label": "Coming up", "field": "coming", "align": "left"},
]

# Column widths, in percent of the card, so the Shares and Options tables of
# one account line up: the six figure columns they share sit at the same
# place in both, and Shares sits over Contracts. Each table's widths add to
# 100 (``test_portfolio`` holds it), and the table is ``table-fixed`` so the
# browser keeps them whatever the cells hold. Fixed classes, one per width.
_W = {7: "w-[7%]", 8: "w-[8%]", 9: "w-[9%]", 10: "w-[10%]",
      12: "w-[12%]", 15: "w-[15%]", 17: "w-[17%]", 22: "w-[22%]",
      28: "w-[28%]", 33: "w-[33%]", 40: "w-[40%]"}
_SHARED_WIDTHS = {"price": 8, "change_pct": 8, "trade_price": 8,
                  "total_pl": 10, "total_pl_pct": 9, "day_pl": 9}
COLUMN_WIDTHS = {
    "HOLDINGS": {"symbol": 8, "name": 33, "quantity": 7, **_SHARED_WIDTHS},
    "OPTION": {"name": 17, "strikes": 15, "expiry": 9, "contracts": 7,
               **_SHARED_WIDTHS},
    "PROGRESS": {"trade": 22, "verdict": 10, "detail": 40, "coming": 28},
}
# On the q-table, for the <table> inside it (Quasar's ``table-class`` prop
# lands on the scroll wrapper, not the table). The fixed layout squeezes
# rather than scrolls, so below the minimum the card scrolls sideways
# instead of wrapping every cell.
ACCOUNT_TABLE_CLASS = "[&_table]:table-fixed [&_table]:min-w-[960px]"


def _sized(columns, widths):
    """The columns with each one's width class on its header. PURE."""
    return [dict(c, headerClasses=_W[widths[c["name"]]]) for c in columns]


# Shares / Options / Other inside one account card: (payload key, title, which
# column set - see ``_table_spec``). Other is anything that is neither (a future, a
# bond, a money-market fund), so no position is ever left off the page.
ACCOUNT_TABLES = (
    ("shares_rows", "Shares", "HOLDINGS"),
    ("option_rows", "Options", "OPTION"),
    ("progress_rows", "Trade progress", "PROGRESS"),
    ("other_rows", "Other", "HOLDINGS"),
)

SECTOR_COLS = [
    {"name": "sector", "label": "Sector", "field": "sector", "align": "left"},
    {"name": "weight", "label": "Weight", "field": "weight"},
    {"name": "benchmark_delta", "label": "vs Benchmark",
     "field": "benchmark_delta"},
]

PERF_COLS = [
    {"name": "symbol", "label": "Symbol", "field": "symbol", "align": "left"},
    {"name": "grade_return", "label": "Return", "field": "grade_return"},
    {"name": "grade_capital", "label": "Capital", "field": "grade_capital"},
    {"name": "grade_risk", "label": "Risk", "field": "grade_risk"},
    {"name": "grade_execution", "label": "Entry", "field": "grade_execution"},
    {"name": "composite", "label": "Overall", "field": "composite"},
    {"name": "ann_return", "label": "Ann. Return", "field": "ann_return"},
    {"name": "vs_sector", "label": "vs Sector", "field": "vs_sector"},
    {"name": "drawdown", "label": "Off Peak", "field": "drawdown"},
    {"name": "top_action", "label": "Suggestion", "field": "top_action",
     "align": "left"},
]

# Which columns hold a NUMBER. Quasar's own column default is RIGHT and the
# kit's is LEFT, so anything numeric that is not named here silently moves left.
# Read off ``portfolio-analyzer/src/view_model.py``, which is what formats every
# one of these cells.
HOLDINGS_NUMERIC = ("quantity", "price", "change_pct", "trade_price", "total_pl",
                    "total_pl_pct", "day_pl")
OPTION_NUMERIC = ("contracts", "price", "change_pct", "trade_price", "total_pl",
                  "total_pl_pct", "day_pl")
# The cells coloured by their sign (each row carries ``<field>_tone``).
TONED_FIELDS = ("change_pct", "total_pl", "total_pl_pct", "day_pl")
SECTOR_NUMERIC = ("weight", "benchmark_delta")
# ⚠ Return / Capital / Risk / Entry are NOT numbers and are deliberately absent:
# ``view_model._grade_cell`` renders a 0–4 score as a LETTER (``grade_letter``
# → F..A) or an em dash, so each cell is one character and takes the same left
# alignment every other text column in the app takes. ``composite`` stays right
# — it is ``"3.4 (A)"``, a magnitude with a fixed-width suffix, so the decimal
# points still line up.
PERF_NUMERIC = ("composite", "ann_return", "vs_sector", "drawdown")


def proxy_status(payload):
    """(text, color) for the proxy indicator."""
    up = bool((payload or {}).get("proxy_up"))
    return ("● Proxy up", UP_COLOR) if up else ("● Proxy down", DOWN_COLOR)


def stream_status(payload):
    """(text, color) for the live-stream indicator."""
    live = bool((payload or {}).get("streaming"))
    return ("● live", UP_COLOR) if live else ("manual refresh", MUTED_COLOR)


def proxy_status_class(payload):
    """(text, Tailwind text-color class) for the proxy indicator."""
    text, color = proxy_status(payload)
    return (text, TXT_UP if color == UP_COLOR else TXT_DOWN)


def stream_status_class(payload):
    """(text, Tailwind text-color class) for the live-stream indicator."""
    text, color = stream_status(payload)
    return (text, TXT_UP if color == UP_COLOR else TXT_MUTED)


def suggestion_text(suggestions, symbol):
    """Full suggestion reasons for ``symbol`` (one per line), or a prompt."""
    if not symbol:
        return "Select a position to see its suggestions."
    sugs = (suggestions or {}).get(symbol) or []
    if not sugs:
        return f"{symbol}: no suggestions."
    return "\n".join(f"[{s.get('action')}] {s.get('reason')}" for s in sugs)


def status_line(payload):
    """Short status: holding count, the account count when more than one (+
    first error, if any)."""
    payload = payload or {}
    n = len(payload.get("holdings_rows") or [])
    base = f"{n} holding(s)"
    accounts = len(payload.get("account_groups") or [])
    if accounts > 1:
        base += f" in {accounts} accounts"
    errs = payload.get("errors") or []
    if errs:
        base += f" · {errs[0]}"
    return base


def _table_spec(which):
    return {"HOLDINGS": (_sized(HOLDINGS_COLS, COLUMN_WIDTHS["HOLDINGS"]),
                         HOLDINGS_NUMERIC),
            "OPTION": (_sized(OPTION_COLS, COLUMN_WIDTHS["OPTION"]),
                       OPTION_NUMERIC),
            "PROGRESS": (_sized(PROGRESS_COLS, COLUMN_WIDTHS["PROGRESS"]), ())}[which]


def account_layout(groups):
    """What the Holdings tab's cards look like, without their numbers: each
    account's name and which of its tables have rows. The tab rebuilds its cards
    only when this changes (an account or a group appears or goes); a stream tick
    writes rows into the tables already there."""
    return tuple(
        (g.get("account"), tuple(bool(g.get(key)) for key, *_ in ACCOUNT_TABLES))
        for g in groups or [])


# A P/L's sign → its text colour: the app's semantic state classes, FIXED
# strings picked by the service's ``*_tone`` (pos / neg / flat).
TONE_CLASS = {"pos": TXT_UP, "neg": TXT_DOWN, "flat": ""}
TONE_CLASSES = f"{TXT_UP} {TXT_DOWN}"
# An option that expires today (0 DTE): its date as an amber badge.
EXPIRY_TODAY_CLASS = f"{_t.BADGE_WARN} px-1.5 py-0.5 font-semibold"

# Cell slots. ⚠ A ``body-cell-<name>`` slot gets the FORMATTED text as
# ``props.value``; the colour comes from a class the page stamped on the row
# (``stamp_rows``), never a style binding (test_no_inline_style).
_PL_SLOT = r'''
  <q-td :props="props">
    <span :class="props.row._{field}_class">{{{{ props.value }}}}</span>
  </q-td>
'''
# A trade's progress verdict → its colour, FIXED classes picked by the
# service's ``verdict_tone`` (pos / neg / warn / flat).
VERDICT_CLASS = {"pos": f"{TXT_UP} font-semibold", "neg": f"{TXT_DOWN} font-semibold",
                 "warn": f"{_t.TXT_WARN} font-semibold", "flat": "font-semibold"}
_VERDICT_SLOT = r'''
  <q-td :props="props">
    <span :class="props.row._verdict_class">{{ props.value }}</span>
  </q-td>
'''
# The trade's name and the sentence wrap: a fixed-layout table would
# otherwise run one over the next column and cut the other off.
_DETAIL_SLOT = r'''
  <q-td :props="props" class="whitespace-normal">{{ props.value }}</q-td>
'''
# What is coming up for the trade: amber when one of its lines is a warning.
_COMING_SLOT = r'''
  <q-td :props="props" class="whitespace-normal">
    <span :class="props.row._coming_class">{{ props.value }}</span>
  </q-td>
'''
_EXPIRY_SLOT = r'''
  <q-td :props="props">
    <span :class="props.row._expiry_class">{{ props.value }}</span>
  </q-td>
'''


def stamp_rows(rows):
    """The rows with the classes their slots read: ``_<field>_class`` for each
    of :data:`TONED_FIELDS` from the service's tones, ``_expiry_class`` when an
    option expires today. Mutates and returns ``rows`` (each caller's own
    parse - ``bus_client.read``)."""
    for r in rows or []:
        for field in TONED_FIELDS:
            r[f"_{field}_class"] = TONE_CLASS.get(r.get(f"{field}_tone"), "")
        r["_expiry_class"] = EXPIRY_TODAY_CLASS if r.get("expires_today") else ""
        r["_coming_class"] = VERDICT_CLASS["warn"] if r.get("coming_tone") == "warn" else ""
        r["_verdict_class"] = VERDICT_CLASS.get(r.get("verdict_tone"), "")
    return rows or []


def account_totals(group):
    """The line under an account's name, as ``(caption, value, class)``: its
    cash and net liquidity (cash + market value) first, then its totals over
    every position, each P/L in its sign's colour."""
    g = group or {}
    return [
        ("Free Cash", g.get("free_cash", "—"), ""),
        ("Net Liquidity", g.get("net_liq", "—"), ""),
        ("Market value", g.get("market_value", "—"), ""),
        ("Day P/L", g.get("day_pl", "—"), TONE_CLASS.get(g.get("day_pl_tone"), "")),
        ("Unrealized P/L", g.get("total_pl", "—"),
         TONE_CLASS.get(g.get("total_pl_tone"), "")),
    ]


def render():
    """Portfolio page: Holdings / Sectors / Performance tabs + suggestion pane."""
    import shell as _shell

    state = {"payload": None, "ver": None, "selected": None}

    with kit.page():
        # ⚠ ``stale=False`` is a DECISION, not a default. ``alerts.py`` measures
        # this view's off-hours cadence twice and the two disagree — line 116
        # says 620 s against a 600 s threshold on a Sunday ("it flaps in and out
        # of stale"), line 146 says 23 s (the 2 s loop) on that SAME Sunday. A
        # stamp that may go amber nightly on a healthy stack is worse than no
        # stamp at all, and the nav badge's own threshold is where that
        # contradiction gets settled — not here.
        head = kit.header("Portfolio", view=VIEW, stale=False)
        with head.actions:
            refresh_btn = kit.button("Refresh", kind="secondary", icon="refresh")

        with ui.row().classes("items-center gap-4 flex-wrap"):
            status_lbl = kit.status_line()
            proxy_lbl = ui.label("").classes("text-sm")
            stream_lbl = ui.label("").classes("text-sm")

        # Holdings / Sectors / Performance as folder-style TABS at the top of the
        # page (2026-07-12 — like the Options pages): rendered into
        # shell.subtab_slot() so they sit under the header in the same position
        # as the group subtabs; falls back inline if the slot is absent.
        def _build_tabs():
            with ui.tabs().classes("compact-tabs").props(
                    "dense no-caps inline-label align=left") as t:
                for _key in ("Holdings", "Sectors", "Performance"):
                    with ui.tab(_key):
                        ui.tooltip(_page_help.subtab_help("/portfolio", _key)
                                   ).props("delay=350 max-width=340px")
            return t

        _slot = _shell.subtab_slot()
        if _slot is not None:
            with _slot:
                tabs = _build_tabs()
        else:
            tabs = _build_tabs()
        _shell.bind_breadcrumb_leaf(tabs, initial="Holdings")   # default on tab_panels

        # Refresh rebuilds the whole model service-side (holdings + baselines +
        # the four comparisons), so all three tabs are stale until it lands. The
        # spinner sits on the region's OUTER element, so nothing a repaint does
        # can delete it — and here nothing clears ``content`` at all: the three
        # tables are written in place (``.rows``/``.update()``) on every
        # throttled stream tick.
        wait = kit.region("Rebuilding the portfolio…")
        with wait.content:
            panels = ui.tab_panels(tabs, value="Holdings") \
                .classes("w-full flush-panels")
            with panels:
                with ui.tab_panel("Holdings"):
                    # One card per account; built by ``_paint_accounts``.
                    accounts_box = ui.column().classes("w-full gap-4")
                with ui.tab_panel("Sectors"):
                    sectors_tbl = kit.table(SECTOR_COLS, row_key="sector",
                                            numeric=SECTOR_NUMERIC)
                with ui.tab_panel("Performance"):
                    perf_tbl = kit.table(PERF_COLS, row_key="symbol",
                                         numeric=PERF_NUMERIC)
                    ui.label("Select a row to see its suggestions.") \
                        .classes(f"text-xs {_t.MUTED} q-mt-sm")
                    detail = ui.label(suggestion_text({}, None)) \
                        .classes(f"text-sm whitespace-pre-wrap {_t.LABEL}")

        def _show_detail():
            detail.text = suggestion_text(
                (state["payload"] or {}).get("suggestions"), state["selected"])

        @guard
        def _on_perf_click(e):
            row = e.args[1] if e.args and len(e.args) > 1 else None
            if row and row.get("symbol") and row["symbol"] != "—":
                state["selected"] = row["symbol"]
                _show_detail()

        perf_tbl.on("rowClick", _on_perf_click)

        # The account cards' live pieces, rebuilt only when ``account_layout``
        # changes: [(totals label, {payload key: table})] in account order.
        cards = {"layout": None, "parts": []}

        def _paint_accounts(groups):
            layout = account_layout(groups)
            if layout != cards["layout"]:
                cards["layout"] = layout
                cards["parts"] = []
                accounts_box.clear()
                with accounts_box:
                    if not groups:
                        kit.empty("No positions.")
                    for g in groups:
                        with ui.column().classes(f"w-full gap-2 {_t.CARD}"):
                            kit.section_title(g.get("account") or "Account")
                            totals = []
                            with ui.row().classes("items-center gap-x-4 gap-y-0 text-sm"):
                                for caption, _v, _c in account_totals(g):
                                    with ui.row().classes("items-center gap-1"):
                                        ui.label(caption).classes(_t.MUTED)
                                        totals.append(ui.label("").classes(_t.LABEL))
                            tables = {}
                            for key, title, spec in ACCOUNT_TABLES:
                                if not g.get(key):
                                    continue
                                ui.label(title).classes(
                                    f"text-sm font-semibold {_t.LABEL} q-mt-sm")
                                cols_, num_ = _table_spec(spec)
                                tbl = kit.table(cols_, row_key="row_id",
                                                numeric=num_)
                                tbl.classes(ACCOUNT_TABLE_CLASS)
                                if spec == "PROGRESS":
                                    tbl.add_slot("body-cell-verdict", _VERDICT_SLOT)
                                    tbl.add_slot("body-cell-detail", _DETAIL_SLOT)
                                    tbl.add_slot("body-cell-trade", _DETAIL_SLOT)
                                    tbl.add_slot("body-cell-coming", _COMING_SLOT)
                                else:
                                    for field in TONED_FIELDS:
                                        tbl.add_slot(f"body-cell-{field}",
                                                     _PL_SLOT.format(field=field))
                                if spec == "OPTION":
                                    tbl.add_slot("body-cell-expiry", _EXPIRY_SLOT)
                                tables[key] = tbl
                            if not tables:
                                kit.empty("No positions in this account.")
                        cards["parts"].append((totals, tables))
            for g, (totals, tables) in zip(groups, cards["parts"]):
                for lbl, (_caption, value, cls) in zip(totals, account_totals(g)):
                    lbl.text = value
                    # Exactly ONE colour class: two text-[...] classes on one
                    # element resolve by stylesheet order, and the plain one won.
                    lbl.classes(remove=f"{TONE_CLASSES} {_t.LABEL}",
                                add=cls or _t.LABEL)
                for key, tbl in tables.items():
                    tbl.rows = stamp_rows(g.get(key))
                    tbl.update()

        def _repaint():
            wait.busy.hide()
            kit.set_busy(refresh_btn, False)
            p = state["payload"] or {}
            _paint_accounts(p.get("account_groups") or [])
            sectors_tbl.rows = p.get("sector_rows") or []
            sectors_tbl.update()
            perf_tbl.rows = p.get("performance_rows") or []
            perf_tbl.update()
            ptext, pclass = proxy_status_class(p)
            proxy_lbl.text = ptext
            proxy_lbl.classes(remove=STATUS_TEXT_CLASSES, add=pclass)
            stext, sclass = stream_status_class(p)
            stream_lbl.text = stext
            stream_lbl.classes(remove=STATUS_TEXT_CLASSES, add=sclass)
            status_lbl.text = status_line(p)
            _show_detail()

        @guard
        def _refresh():
            # The button holds its own spinner and the region scrims the tabs.
            # The old status write said the same thing a third time, in the line
            # that carries the holding count — and nothing put the count back
            # until the next repaint.
            bus_client.request("portfolio", {"type": "refresh"})
            kit.set_busy(refresh_btn)
            wait.busy.show()

        refresh_btn.on_click(_refresh)

        @guard
        def _poll():
            v = bus_client.read_version(VIEW)
            if v != state["ver"]:
                state["ver"] = v
                state["payload"] = bus_client.read(VIEW) or None
                _repaint()

        # Initial paint from cache (graceful-empty when the service is cold).
        state["ver"] = bus_client.read_version(VIEW)
        state["payload"] = bus_client.read(VIEW) or None
        _repaint()
        ui.timer(2.0, _poll)
