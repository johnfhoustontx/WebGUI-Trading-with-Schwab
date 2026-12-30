"""Portfolio page (Tier-3 reader) — sector breakdown, vs-sector perf, live P/L.

This page holds **no engine call**. The model build (sector breakdown, the four
sector comparisons, per-symbol baselines), the live quote stream, and all display
formatting live in ``services/portfolio_svc``; the page reads the cached
``PortfolioModel`` (already-formatted display rows) and renders three tabs —
Holdings / Sectors / Performance — plus a per-position suggestion detail pane.

**Holdings is by account** (2026-11-24): one card per linked Schwab account,
named by its alias, each with a Shares table and an Options table (whose last
column is each trade's progress), and a vertical spread is ONE options row, as is a butterfly, a backspread or an iron condor
made of two spreads (the pairing is the service's,
``portfolio-analyzer/src/grouping.py``). Sectors and Performance stay
whole-book, keyed by symbol.

**Rescue** (2026-12-01): an Options row the service gave a ``rescue_spec``
(its Progress is one of ``[rescue] verdicts``, shipped as every word) has a
Rescue button in the table's last column. **The button is a thermometer**
(2026-12-30): it shows the LARGEST of the row's three ``chances``
(``portfolio_svc/chances.py``: assignment, the stop reached first, the target
reached first) with its name and colour, all three on hover, and reads plain
"Rescue" on a row with none. The Review dialog draws the three as bars. It opens ONE dialog with the ranked rescue
menu for that trade: the page sends the spec back as ``rescue_adhoc`` with
``slot = "portfolio"`` on ``cmd:options`` and reads the answer from
``options:rescue:portfolio``, a key of its own, so the Rescue page's Ad-hoc
tab never paints it. These are REAL positions: nothing is applied or sent to
Schwab; each card that is an order has its ThinkorSwim text behind a Copy
button (``pages/options/tos_rescue.py``).

**Review** (2026-12-02): EVERY Options row the service gave a
``review_spec`` has a Review button in the same column. It opens ONE dialog:
the page sends ``trade_review`` with the spec and a fresh ``request_id`` on
``cmd:options`` and paints ``options:trade_review`` only when its
``request_id`` is that click's. The app prices the moves (the rescue menu,
plus the gain-side moves for a trade in profit) and Claude picks from them;
every figure is the app's (``options_svc/trade_review.py``). Nothing is sent
to Schwab: the same Copy buttons as Rescue.

**Exits** (2026-12-19): an Options row the service gave an ``exits_spec``
(its trade lacks a working stop or a working take-profit at Schwab, its
account's orders read) has an Exits button in the same column. It opens the
exits dialog (``pages/fill_banner.exits_dialog``): the missing exits as
ThinkorSwim text, priced off the trade's fill when the app watched it fill
(``live_order:fills``), else off its opening price. Once both orders are
working the service stops giving the spec and the button goes. Nothing is sent.

* **Refresh** → ``{"type":"refresh"}`` on ``cmd:portfolio`` — the service
  rebuilds the model and restarts the stream on the fresh holdings.

A version-poll on ``portfolio:positions`` repaints from the cache (the service
re-publishes on each throttled stream tick, so P/L updates live); the state
persists across navigation (single-user). The pure display builders
(``proxy_status``/``stream_status``/``suggestion_text``/``status_line``) are
unit-tested.
"""
import screen_names
import logging
import time
import uuid

import app_settings
import bus_client
import page_help as _page_help
from nicegui import ui

from pages import ui_kit as kit
from pages.ui_guard import guard, is_deleted_error
from pages.options import rescue as _rescue
from pages.options import theme as _t
from pages.options import tos_rescue as _tos_rescue

log = logging.getLogger("webgui.portfolio")
# The clock the Review wait is measured on; a test moves it.
_clock = time.monotonic

VIEW = "portfolio:positions"
# The Rescue dialog's answer (``options_svc.handlers.RESCUE_SLOTS``).
RESCUE_SLOT = "portfolio"
RESCUE_VIEW = f"options:rescue:{RESCUE_SLOT}"
RESCUE_EVENT = "rescue"
EXITS_EVENT = "exits"
FILLS_VIEW = "live_order:fills"
EXITS_POSITION_TEXT = ("Priced off the trade's opening price as Schwab holds it "
                       "(its average cost, fees included).")
EXITS_FILL_TEXT = "Priced off the fill the app watched."
RESCUE_NOTE = ("A real position. Nothing is sent to Schwab from here: copy an "
               "order and place it in ThinkorSwim.")
RESCUE_WAIT_TEXT = "Building the rescue menu…"
RESCUE_EMPTY_TEXT = "No rescue choices for this trade right now."
RESCUE_HOLD_TITLE = "If you do nothing"

# The Review dialog's answer (``options_svc.handlers.CACHE_TRADE_REVIEW``).
REVIEW_VIEW = "options:trade_review"
REVIEW_EVENT = "review"
REVIEW_NOTE = ("Claude picks from the moves the app priced; every figure is the "
               "app's. A real position: nothing is sent to Schwab from here.")
REVIEW_WAIT_TEXT = "Claude is reviewing the trade. This can take up to two minutes…"
# The spinner's backstop: a review is one Claude call after a few chain reads.
# Past it the page stops waiting and says so, rather than leave an empty dialog.
REVIEW_WAIT_SEC = 240
REVIEW_LATE_TEXT = ("No review came back for this trade. Close this and press "
                    "Review again; if it happens twice, reload the page.")
REVIEW_FAILED_TEXT = ("The review came back but could not be drawn. Reload the "
                      "page and press Review again.")
CHANCES_TITLE = "The chances, by expiration"
CHANCES_NOTE = ("Estimates from the volatility in this trade's option prices, "
                "as of when you opened this.")
CHANCES_EMPTY_TEXT = "No chances for this trade right now."
CHANCE_NO_ASSIGN_TEXT = "Does not apply"
REVIEW_READ_TITLE = "Claude's read"
REVIEW_WATCH_TITLE = "Watch"
REVIEW_PICKS_TITLE = "Claude's picks"
REVIEW_OTHERS_TITLE = "Every other move ({n})"
REVIEW_MOVES_TITLE = "The moves ({n})"
REVIEW_FACTS_TITLE = "What Claude was given ({n})"

# The proxy up/down and stream live/manual indicators are a STATE reading, not
# P/L — so they take the app's semantic state colours rather than a palette of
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
    {"name": "trade_price", "label": "Trade Price", "field": "trade_price"},
    {"name": "total_pl", "label": "Unrealized P/L $", "field": "total_pl"},
    {"name": "total_pl_pct", "label": "Unrealized P/L %", "field": "total_pl_pct"},
    {"name": "day_pl", "label": "Day P/L", "field": "day_pl"},
    # Nothing in it: the Options table's Progress column sits to the right of
    # the figures, and this keeps the two tables' figure columns in line.
    {"name": "pad", "label": "", "field": "pad", "align": "left"},
]

# The Options table under each account (``view_model.OPTION_COLUMNS``). One row
# per option position, and a vertical spread - a long and a short leg of one
# underlying, expiration and right - is ONE row.
OPTION_COLS = [
    {"name": "name", "label": "Name", "field": "name", "align": "left"},
    {"name": "strikes", "label": "Strikes", "field": "strikes", "align": "left"},
    {"name": "expiry", "label": "Expiry", "field": "expiry", "align": "left"},
    {"name": "contracts", "label": "Contracts", "field": "contracts"},
    {"name": "price", "label": "Current price", "field": "price"},
    {"name": "trade_price", "label": "Trade Price", "field": "trade_price"},
    {"name": "total_pl", "label": "Unrealized P/L $", "field": "total_pl"},
    {"name": "total_pl_pct", "label": "Unrealized P/L %", "field": "total_pl_pct"},
    {"name": "day_pl", "label": "Day P/L", "field": "day_pl"},
    # How the trade is doing (``portfolio_svc/progress.py``): a verdict from a
    # fixed set; where it stands, and what is coming up, is its hover text.
    {"name": "verdict", "label": "Progress", "field": "verdict", "align": "left"},
    # The Review button on every row the service gave a ``review_spec``, and
    # the Rescue button beside it, at the far right, on a row it gave a
    # ``rescue_spec``.
    {"name": "rescue", "label": "", "field": "rescue", "align": "left"},
]

# Column widths, in percent of the card, so the Shares and Options tables of
# one account line up: the five figure columns they share sit at the same
# place in both, Shares sits over Contracts, and the Shares table's empty
# last column sits under Progress and the two buttons. Each table's widths add to
# 100 (``test_portfolio`` holds it), and the table is ``table-fixed`` so the
# browser keeps them whatever the cells hold. Fixed classes, one per width.
_W = {6: "w-[6%]", 7: "w-[7%]", 8: "w-[8%]", 9: "w-[9%]", 10: "w-[10%]",
      11: "w-[11%]", 12: "w-[12%]", 13: "w-[13%]", 15: "w-[15%]", 19: "w-[19%]",
      17: "w-[17%]", 24: "w-[24%]", 25: "w-[25%]"}
_SHARED_WIDTHS = {"price": 7, "trade_price": 7,
                  "total_pl": 8, "total_pl_pct": 8, "day_pl": 7}
COLUMN_WIDTHS = {
    "HOLDINGS": {"symbol": 8, "name": 24, "quantity": 6, **_SHARED_WIDTHS,
                 "pad": 25},
    # The last column holds Exits, Review and the thermometer side by side:
    # 17% is 214 px at the table's 1260 px floor, room for "72% Target" whole.
    "OPTION": {"name": 13, "strikes": 11, "expiry": 8, "contracts": 6,
               **_SHARED_WIDTHS, "verdict": 8, "rescue": 17},
}
# On the q-table, for the <table> inside it (Quasar's ``table-class`` prop
# lands on the scroll wrapper, not the table). The fixed layout squeezes
# rather than scrolls, so below the minimum the card scrolls sideways
# instead of wrapping every cell. The body cells are tighter than the kit's
# dense table (2 px above and below, rows 24 px), matching the short buttons.
ACCOUNT_TABLE_CLASS = ("[&_table]:table-fixed [&_table]:min-w-[1260px] "
                       "[&_tbody_td]:!py-0.5 [&_tbody_td]:!h-[24px] [&_tbody_tr]:!h-[24px]")


# Every figure on this page reaches the browser as TEXT the service formatted
# ("+$120.50", "-$50.00", "+8.00%", "1,250", "3.4 (A)"), and Quasar sorts text
# by its characters: "+$9.00" before "-$50.00", "$1,000.00" before "$200.00".
# A numeric column is sorted on the number its text holds instead. A cell with
# no number (the em dash) sorts below every number.
NUMERIC_SORT = (
    "(a, b) => { const n = (v) => { const x = parseFloat(String(v ?? '')"
    ".replace(/[^0-9.+-]/g, '')); return Number.isNaN(x) ? -Infinity : x; }; "
    "const x = n(a), y = n(b); return x < y ? -1 : (x > y ? 1 : 0); }")


def numeric_sorted(columns, numeric):
    """The columns with :data:`NUMERIC_SORT` on each one named in ``numeric``.
    PURE."""
    return [dict(c, **{":sort": NUMERIC_SORT}) if c["name"] in numeric else c
            for c in columns]


def _sized(columns, widths):
    """The columns with each one's width class on its header. PURE."""
    return [dict(c, headerClasses=_W[widths[c["name"]]]) for c in columns]


# Shares / Options / Other inside one account card: (payload key, title, which
# column set - see ``_table_spec``). Other is anything that is neither (a future, a
# bond, a money-market fund), so no position is ever left off the page.
ACCOUNT_TABLES = (
    ("shares_rows", "Shares", "HOLDINGS"),
    ("option_rows", "Options", "OPTION"),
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
HOLDINGS_NUMERIC = ("quantity", "price", "trade_price", "total_pl",
                    "total_pl_pct", "day_pl")
OPTION_NUMERIC = ("contracts", "price", "trade_price", "total_pl",
                  "total_pl_pct", "day_pl")
# The cells coloured by their sign (each row carries ``<field>_tone``).
TONED_FIELDS = ("total_pl", "total_pl_pct", "day_pl")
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
                       OPTION_NUMERIC)}[which]


# ── each table's sort, kept across rebuilds ────────────────────────────────
# NiceGUI keeps a table's sort on the element, so every table built again (a
# page reload, the cards rebuilt when an account's tables change) came back in
# the default order: the operator's Day P/L sort was lost on a refresh
# (2026-12-02). The last sort of each table is kept in app_settings
# ("portfolio_sort") and put back when the table is built.
SORT_SETTING = "portfolio_sort"


def sort_key(table, account=None) -> str:
    """The key one table's sort is kept under: ``OPTION:<account>``,
    ``HOLDINGS:<account>``, ``sectors``, ``performance``. PURE."""
    return f"{table}:{account}" if account is not None else table


def saved_pagination(saved, key):
    """The pagination a table is built with, from the saved sorts: every row
    (``rowsPerPage`` 0, as ``kit.table`` builds it) in the saved order, or
    ``None`` (the default order) when none is saved or it is unreadable.
    PURE."""
    entry = saved.get(key) if isinstance(saved, dict) else None
    if not isinstance(entry, dict):
        return None
    by = entry.get("sortBy")
    if not isinstance(by, str) or not by:
        return None
    return {"rowsPerPage": 0, "sortBy": by, "descending": bool(entry.get("descending"))}


def remember_sort(saved, key, pagination):
    """The saved sorts with ``key``'s set to ``pagination``'s (a copy; a
    cleared sort removes it), or ``None`` when nothing changed and there is
    nothing to write. PURE."""
    saved = dict(saved) if isinstance(saved, dict) else {}
    pagination = pagination if isinstance(pagination, dict) else {}
    by = pagination.get("sortBy")
    new = ({"sortBy": by, "descending": bool(pagination.get("descending"))}
           if isinstance(by, str) and by else None)
    if saved.get(key) == new:
        return None
    if new is None:
        saved.pop(key, None)
    else:
        saved[key] = new
    return saved


def keep_sort(tbl, key) -> None:
    """Build ``tbl`` in its saved order and save every sort click on it."""
    start = saved_pagination(app_settings.get(SORT_SETTING), key)
    if start is not None:
        tbl.pagination = start

    @guard
    def _changed(e):
        out = remember_sort(app_settings.get(SORT_SETTING), key, e.value)
        if out is not None:
            app_settings.set(SORT_SETTING, out)

    tbl.on_pagination_change(_changed)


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

# The three chances: kind -> (word on the thermometer, name in the hover text
# and the Review dialog, fixed colour class). In the order they are listed.
CHANCES = {
    "assign": ("Assign", "Assignment risk", f"!{_t.TXT_PRIMARY}"),
    "stop": ("Stop", "Chance the stop is reached first", f"!{TXT_DOWN}"),
    "target": ("Target", "Chance the target is reached first", f"!{TXT_UP}"),
}

# Cell slots. ⚠ A ``body-cell-<name>`` slot gets the FORMATTED text as
# ``props.value``; the colour comes from a class the page stamped on the row
# (``stamp_rows``), never a style binding (test_no_inline_style).
_PL_SLOT = r'''
  <q-td :props="props">
    <span :class="props.row._{field}_class">{{{{ props.value }}}}</span>
  </q-td>
'''
# A trade's progress verdict -> its colour, FIXED classes picked by the
# service's ``verdict_tone`` (pos / neg / warn / flat).
VERDICT_CLASS = {"pos": f"{TXT_UP} font-semibold", "neg": f"{TXT_DOWN} font-semibold",
                 "warn": f"{_t.TXT_WARN} font-semibold", "flat": "font-semibold"}
# The verdict, with where the trade stands (and what is coming up) as its
# hover text. A row with no reading has none and shows no tooltip.
# An amber mark follows it when something coming up for the trade is a warning;
# hovering the mark names the warning (``coming_warn``: the warning lines only).
_VERDICT_SLOT = rf'''
  <q-td :props="props">
    <span :class="props.row._verdict_class">{{{{ props.value }}}}
      <q-tooltip v-if="props.row.verdict_detail" max-width="360px"
                 class="text-sm whitespace-pre-line">{{{{ props.row.verdict_detail }}}}</q-tooltip>
    </span>
    <span v-if="props.row.coming_tone === 'warn'" class="{_t.TXT_WARN} cursor-help"> &#9888;
      <q-tooltip v-if="props.row.coming_warn" max-width="360px"
                 class="text-sm whitespace-pre-line">{{{{ props.row.coming_warn }}}}</q-tooltip>
    </span>
  </q-td>
'''
# The last column: Review on every row the service gave a ``review_spec``,
# and Rescue beside it, at the cell's far right and in the faded red of the
# kit's ghost danger, only on a row it gave a ``rescue_spec`` (its Progress is
# one of ``[rescue] verdicts`` and the rescue engine can read the trade). The
# whole row goes back with the click; the page reads its spec.
# Rescue is the thermometer: a bulb, then a tube filled to the largest chance
# with its figure and name written over it. The fill's colour is a FIXED class
# per kind; ``q-linear-progress`` draws the level, so no style is bound here.
# All are short and wide (2026-12-15, the operator): ``ROW_BUTTON`` drops the
# kit's 34 px button height to 20 px and lets each button share the cell's width,
# so a row with buttons is no taller than one without.
ROW_BUTTON = "!min-h-[20px] !py-0 !px-2 flex-1 text-xs"
METER_BUTTON = "!min-h-[20px] !py-0 !px-1 flex-[2] min-w-[92px] text-xs"
_RESCUE_SLOT = rf'''
  <q-td :props="props">
    <div class="flex flex-row flex-nowrap items-center justify-between gap-1">
      <q-btn v-if="props.row.exits_spec" dense no-caps unelevated label="Exits"
             class="{kit.button_classes("primary")} {ROW_BUTTON}"
             @click.stop="() => $parent.$emit('{EXITS_EVENT}', props.row)">
        {kit.slot_tooltip('This trade has no working stop or take-profit at Schwab: copy them for ThinkorSwim')}
      </q-btn>
      <q-btn v-if="props.row.review_spec" dense no-caps unelevated label="Review"
             class="{kit.button_classes("secondary")} {ROW_BUTTON}"
             @click.stop="() => $parent.$emit('{REVIEW_EVENT}', props.row)">
        {kit.slot_tooltip('Ask Claude for ways to keep more of the gain or cut the loss')}
      </q-btn>
      {kit.slot_meter_button(RESCUE_EVENT, gate="props.row.rescue_spec && props.row._chance_text",
                             text="_chance_text", value="_chance_value", tone="_chance_class",
                             tip="_chance_tip", says="Rescue choices", classes=METER_BUTTON)}
      <q-btn v-else-if="props.row.rescue_spec" dense no-caps unelevated label="Rescue"
             class="{kit.button_classes("danger")} {ROW_BUTTON}"
             @click.stop="() => $parent.$emit('{RESCUE_EVENT}', props.row)">
        {kit.slot_tooltip('See the rescue choices for this trade')}
      </q-btn>
    </div>
  </q-td>
'''
# The strikes: the short one red and the long one green, FIXED classes. A
# butterfly or an iron condor has three or four (``strike_parts``, ascending,
# each red when sold and green when bought) and may wrap onto a second line.
# A row with neither (an option whose symbol could not be read) shows the
# service's own text.
_STRIKES_SLOT = rf'''
  <q-td :props="props" :class="props.row.strike_parts ? 'whitespace-normal' : ''">
    <span v-if="props.row.strike_short" class="{TXT_DOWN}">{{{{ props.row.strike_short }}}}</span>
    <span v-if="props.row.strike_short && props.row.strike_long"> / </span>
    <span v-if="props.row.strike_long" class="{TXT_UP}">{{{{ props.row.strike_long }}}}</span>
    <template v-if="props.row.strike_parts" v-for="(part, i) in props.row.strike_parts" :key="i">
      <span v-if="i"> / </span>
      <span :class="part.short ? '{TXT_DOWN}' : '{TXT_UP}'">{{{{ part.text }}}}</span>
    </template>
    <span v-if="!props.row.strike_parts && !props.row.strike_short && !props.row.strike_long">{{{{ props.value }}}}</span>
  </q-td>
'''
_EXPIRY_SLOT = r'''
  <q-td :props="props">
    <span :class="props.row._expiry_class">{{ props.value }}</span>
  </q-td>
'''


def chance_lines(row):
    """``[(name, percent or None, colour class)]`` for a row's three chances,
    or [] when the service gave it none. PURE."""
    chances = row.get("chances") if isinstance(row, dict) else None
    if not isinstance(chances, dict):
        return []
    return [(name, chances.get(kind), cls)
            for kind, (_word, name, cls) in CHANCES.items()]


def chance_stamps(row) -> dict:
    """What the thermometer's slot reads: the largest chance as text, as a 0 to
    1 level and as a colour class, and all three as hover text. Empty on a row
    with no reading, which then draws the plain Rescue button. PURE."""
    lines, top = chance_lines(row), (row or {}).get("chance_top")
    if not lines or top not in CHANCES or row["chances"].get(top) is None:
        return {}
    value = row["chances"][top]
    tip = [f"{name}: {CHANCE_NO_ASSIGN_TEXT.lower() if pct is None else f'{pct}%'}"
           for name, pct, _cls in lines]
    return {"_chance_text": f"{value}% {CHANCES[top][0]}", "_chance_value": value / 100,
            "_chance_class": CHANCES[top][2],
            "_chance_tip": "\n".join(tip + ["Click for the rescue choices."])}


def stamp_rows(rows):
    """The rows with the classes their slots read: ``_<field>_class`` for each
    of :data:`TONED_FIELDS` from the service's tones, ``_expiry_class`` when an
    option expires today. Mutates and returns ``rows`` (each caller's own
    parse - ``bus_client.read``)."""
    for r in rows or []:
        for field in TONED_FIELDS:
            r[f"_{field}_class"] = TONE_CLASS.get(r.get(f"{field}_tone"), "")
        r["_expiry_class"] = EXPIRY_TODAY_CLASS if r.get("expires_today") else ""
        r["_verdict_class"] = VERDICT_CLASS.get(r.get("verdict_tone"), "")
        r.update(chance_stamps(r))
    return rows or []


def rescue_request(row):
    """The command a Rescue click sends, or None for a row with no spec. PURE."""
    spec = row.get("rescue_spec") if isinstance(row, dict) else None
    if not isinstance(spec, dict) or not spec.get("symbol"):
        return None
    return {"type": "rescue_adhoc", "args": {"spec": spec, "slot": RESCUE_SLOT}}


def rescue_answers(advisory, spec) -> bool:
    """Whether ``advisory`` is the answer for ``spec`` rather than an older
    trade's menu still on the key. An error names no trade, so it always
    answers: the click that is waiting is the one it is about. PURE."""
    adv = advisory if isinstance(advisory, dict) else {}
    if not adv:
        return False
    if adv.get("error"):
        return True
    return all(str(adv.get(key) or "").upper() == str(spec.get(key) or "").upper()
               for key in ("symbol", "strategy"))


def review_request(row, request_id):
    """The command a Review click sends, or None for a row with no spec. PURE."""
    spec = row.get("review_spec") if isinstance(row, dict) else None
    if not isinstance(spec, dict) or not spec.get("symbol"):
        return None
    return {"type": "trade_review", "args": {"spec": spec, "request_id": request_id}}


def review_answers(answer, request_id) -> bool:
    """Whether ``answer`` is the reply to the click ``request_id``, not an
    older review still on the key. PURE."""
    return isinstance(answer, dict) and bool(request_id) \
        and answer.get("request_id") == request_id


def review_sections(answer):
    """What the Review dialog draws, in order, as plain data. PURE.

    ``{"session", "note", "read", "watch", "picks": [(why, move)],
    "others": [move], "facts": [str], "others_title", "facts_title"}``: the
    picks resolved to their moves (a pick naming no move is dropped), the rest
    of the moves in the app's order. ``session`` is the service's closed-market
    note, shown whether or not Claude's read was."""
    a = answer if isinstance(answer, dict) else {}
    moves = [m for m in a.get("moves") or [] if isinstance(m, dict)]
    by_id = {m.get("id"): m for m in moves}
    picks = [(p.get("why") or "", by_id[p.get("move")])
             for p in (a.get("picks") or []) if isinstance(p, dict)
             and p.get("move") in by_id] if a.get("ok") else []
    picked = {m.get("id") for _why, m in picks}
    others = [m for m in moves if m.get("id") not in picked]
    facts = [str(f) for f in a.get("facts") or []]
    return {"session": a.get("session_note") or "", "note": a.get("note") or "",
            "read": a.get("read") or "" if a.get("ok") else "",
            "watch": a.get("watch") or "" if a.get("ok") else "",
            "picks": picks, "others": others, "facts": facts,
            "others_title": (REVIEW_OTHERS_TITLE if picks else REVIEW_MOVES_TITLE)
            .format(n=len(others)),
            "facts_title": REVIEW_FACTS_TITLE.format(n=len(facts))}


def exits_lines(spec, price, source):
    """The exits dialog's lines for a row: what it lacks, and what the prices
    are worked from. PURE."""
    missing = (spec or {}).get("missing") or []
    lacks = {("limit", "stop"): "no working stop and no take-profit",
             ("limit",): "no working take-profit", ("stop",): "no working stop"}.get(
        tuple(missing), "no working exits")
    price_text = f"{float(price):.2f}" if isinstance(price, (int, float)) else "?"
    side = "debit" if (spec or {}).get("debit") else "credit"
    return [f"Schwab holds {lacks} for this trade. Opened at {price_text} {side}.",
            EXITS_FILL_TEXT if source == "fill" else EXITS_POSITION_TEXT]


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
        head = kit.header(screen_names.name("/portfolio"), view=VIEW, stale=False)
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
                    sectors_tbl = kit.table(numeric_sorted(SECTOR_COLS, SECTOR_NUMERIC),
                                            row_key="sector",
                                            numeric=SECTOR_NUMERIC)
                    keep_sort(sectors_tbl, sort_key("sectors"))
                with ui.tab_panel("Performance"):
                    perf_tbl = kit.table(numeric_sorted(PERF_COLS, PERF_NUMERIC),
                                         row_key="symbol",
                                         numeric=PERF_NUMERIC)
                    keep_sort(perf_tbl, sort_key("performance"))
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

        # ── Rescue: ONE dialog, built here at the page's own level (a dialog
        # built inside the account cards would die with the next rebuild) and
        # retitled per trade.
        rescue_dlg = kit.info_dialog("Rescue", width="w-[860px]")
        rescue_dlg.content.classes("max-h-[75vh] overflow-y-auto no-wrap")
        with rescue_dlg.content:
            ui.label(RESCUE_NOTE).classes(f"text-sm {_t.MUTED}")
            rescue_head = ui.label("").classes(f"text-sm font-semibold {_t.LABEL}")
            # What doing nothing can still make or lose, to weigh each choice
            # against. Repainted with the menu.
            rescue_hold = ui.column().classes("w-full gap-1")
            rescue_menu = kit.region(RESCUE_WAIT_TEXT)
        # ``spec``: the trade whose menu is wanted. ``ver``: the answer key's
        # version when it was asked for, so an older menu is never painted.
        rescue = {"spec": None, "ver": None, "waiting": False}

        # ── Review: ONE dialog too, painted only with the answer whose
        # ``request_id`` is the last click's.
        review_dlg = kit.info_dialog("Review", width="w-[860px]")
        review_dlg.content.classes("max-h-[75vh] overflow-y-auto no-wrap")
        with review_dlg.content:
            ui.label(REVIEW_NOTE).classes(f"text-sm {_t.MUTED}")
            # The clicked row's three chances: drawn at the click, so they are
            # there while Claude is still reading.
            review_chances = ui.column().classes("w-full gap-1")
            review_hold = ui.column().classes("w-full gap-1")
            # The poll gives up at REVIEW_WAIT_SEC and says so; the spinner's
            # own backstop sits just past it, for a poll that has stopped.
            review_body = kit.region(REVIEW_WAIT_TEXT, timeout=REVIEW_WAIT_SEC + 10)
        review = {"spec": None, "request_id": None, "started": None, "waiting": False}

        @guard
        def _copied(e):
            from pages.options import detail as _detail
            if _detail.tos_copied(getattr(e, "args", None)):
                kit.toast("ok", _detail.TOS_COPIED_TEXT)
            else:
                kit.toast("warn", _detail.TOS_REFUSED_TEXT)

        def _copy_buttons(spec, candidate):
            from pages.options import detail as _detail
            found = _tos_rescue.orders(spec, candidate)
            if not found:
                return
            with ui.row().classes("items-center gap-2"):
                for order in found:
                    kit.button(order["label"], kind="secondary",
                               icon="content_copy", tooltip=order["summary"]) \
                        .on("click", _copied,
                            js_handler=_detail.tos_copy_js(order["text"]))

        def _paint_rescue(adv):
            spec = rescue["spec"]
            rescue_menu.busy.hide()
            rescue_menu.content.clear()
            cards = _rescue.candidate_card_rows(adv)
            rescue_hold.clear()
            hold = _rescue.hold_cells(adv)
            if hold and cards and not adv.get("error"):
                with rescue_hold:
                    ui.label(RESCUE_HOLD_TITLE).classes(f"text-sm {_t.MUTED}")
                    _rescue.draw_outcome(hold, _rescue.outcome_note(
                        adv.get("hold"), _rescue.HOLD_NOTE))
            if adv.get("error") or not cards:
                rescue_head.text = ""
                with rescue_menu.content:
                    kit.empty(str(adv.get("error") or RESCUE_EMPTY_TEXT))
                return
            rescue_head.text = _rescue.summary_line(adv)
            with rescue_menu.content:
                _rescue.draw_verdict(adv)
            for card, cand in zip(cards, adv.get("candidates") or []):
                _rescue.render_candidate_card(
                    rescue_menu.content, card,
                    footer=lambda cand=cand: _copy_buttons(spec, cand))

        def _review_card(container, move):
            (card,) = _rescue.candidate_card_rows({"candidates": [move]}) or [None]
            if card is None:
                return
            card["title"] = f"{move.get('id')} · {card['title']}"
            _rescue.render_candidate_card(
                container, card,
                footer=lambda move=move: _copy_buttons(review["spec"], move))

        def _paint_chances(row):
            review_chances.clear()
            lines = chance_lines(row)
            with review_chances:
                ui.label(CHANCES_TITLE).classes(f"text-sm font-semibold {_t.LABEL}")
                if not lines:
                    ui.label(CHANCES_EMPTY_TEXT).classes(f"text-sm {_t.MUTED}")
                    return
                for name, pct, cls in lines:
                    with ui.row().classes("w-full items-center gap-3 flex-nowrap"):
                        ui.label(name).classes(f"text-sm w-[230px] shrink-0 {_t.LABEL}")
                        if pct is None:
                            ui.label(CHANCE_NO_ASSIGN_TEXT).classes(f"text-sm {_t.MUTED}")
                            continue
                        ui.linear_progress(pct / 100, size="12px", show_value=False,
                                           color=None).props("rounded").classes(f"flex-1 {cls}")
                        ui.label(f"{pct}%").classes(
                            f"text-sm font-semibold w-[44px] text-right {cls}")
                ui.label(CHANCES_NOTE).classes(f"text-xs {_t.MUTED}")

        def _paint_review(answer):
            review_body.busy.hide()
            review_body.content.clear()
            review_hold.clear()
            parts = review_sections(answer)
            hold = _rescue.hold_cells(answer)
            if hold and (answer.get("moves") or []):
                with review_hold:
                    ui.label(RESCUE_HOLD_TITLE).classes(f"text-sm {_t.MUTED}")
                    _rescue.draw_outcome(hold, _rescue.outcome_note(
                        answer.get("hold"), _rescue.HOLD_NOTE))
            box = review_body.content
            with box:
                for warn in (parts["session"], parts["note"]):
                    if warn:
                        ui.label(warn).classes(f"text-sm {_t.TXT_WARN}")
                for title, text in ((REVIEW_READ_TITLE, parts["read"]),
                                    (REVIEW_WATCH_TITLE, parts["watch"])):
                    if text:
                        ui.label(title).classes(f"text-sm {_t.MUTED}")
                        ui.label(text).classes(f"text-sm {_t.LABEL}")
                if parts["picks"]:
                    ui.label(REVIEW_PICKS_TITLE).classes(f"text-sm {_t.MUTED}")
            for why, move in parts["picks"]:
                with box:
                    ui.label(f"{move.get('id')}: {why}").classes(
                        f"text-sm font-semibold {_t.LABEL}")
                _review_card(box, move)
            if parts["others"]:
                with box:
                    others = ui.expansion(parts["others_title"],
                                          value=not parts["picks"]).classes("w-full")
                with others:
                    others_box = ui.column().classes("w-full gap-2")
                for move in parts["others"]:
                    _review_card(others_box, move)
            if parts["facts"]:
                with box:
                    with ui.expansion(parts["facts_title"]).classes("w-full"):
                        for line in parts["facts"]:
                            ui.label(line).classes(f"text-sm {_t.MUTED}")
            if not (parts["note"] or parts["read"] or parts["others"] or parts["picks"]):
                with box:
                    kit.empty(RESCUE_EMPTY_TEXT)

        @guard
        def _open_review(e):
            row = e.args if isinstance(e.args, dict) else None
            request_id = uuid.uuid4().hex
            command = review_request(row, request_id)
            if command is None:
                return
            review.update(spec=command["args"]["spec"], request_id=request_id,
                          waiting=True, started=_clock())
            title = command["args"]["spec"].get("title") or row.get("name") or ""
            review_dlg.title.text = f"Review: {title}".strip()
            _paint_chances(row)
            review_hold.clear()
            review_body.content.clear()
            review_body.busy.show()
            bus_client.request("options", command)
            review_dlg.open()
            log.info("review asked: %s (request %s)",
                     command["args"]["spec"].get("symbol"), request_id)

        def _say(text):
            review_body.busy.hide()
            review_body.content.clear()
            review_hold.clear()
            with review_body.content:
                kit.empty(text)

        @guard
        def _poll_review():
            # The answer is read whole on every tick while a click waits (about
            # 10 KB, for at most REVIEW_WAIT_SEC), never gated on the version
            # counter: ``cache_set`` moves ``:ver`` before the payload lands, so
            # a gate that remembered a version it read beside the OLDER payload
            # would never look again.
            if not review["waiting"]:
                return
            answer = bus_client.read(REVIEW_VIEW) or {}
            rid = review["request_id"]
            if review_answers(answer, rid):
                review["waiting"] = False
                log.info("review answered: %s (request %s, ok %s)",
                         (review["spec"] or {}).get("symbol"), rid, answer.get("ok"))
                try:
                    _paint_review(answer)
                except Exception as exc:  # noqa: BLE001 -- say so, never a blank dialog
                    if is_deleted_error(exc):
                        return
                    log.exception("review %s could not be drawn", rid)
                    _say(REVIEW_FAILED_TEXT)
                return
            if _clock() - (review["started"] or 0) >= REVIEW_WAIT_SEC:
                review["waiting"] = False
                log.warning("review %s: no answer after %s s (the view holds request %s)",
                            rid, REVIEW_WAIT_SEC, answer.get("request_id"))
                _say(REVIEW_LATE_TEXT)

        @guard
        def _open_rescue(e):
            row = e.args if isinstance(e.args, dict) else None
            command = rescue_request(row)
            if command is None:
                return
            rescue.update(spec=command["args"]["spec"], waiting=True,
                          ver=bus_client.read_version(RESCUE_VIEW))
            rescue_dlg.title.text = \
                f"Rescue: {row.get('rescue_title') or row.get('name') or ''}".strip()
            rescue_head.text = ""
            rescue_hold.clear()
            rescue_menu.content.clear()
            rescue_menu.busy.show()
            bus_client.request("options", command)
            rescue_dlg.open()

        @guard
        def _poll_rescue():
            if not rescue["waiting"]:
                return
            v = bus_client.read_version(RESCUE_VIEW)
            if v == rescue["ver"]:
                return
            rescue["ver"] = v
            adv = bus_client.read(RESCUE_VIEW) or {}
            if not rescue_answers(adv, rescue["spec"]):
                return                  # an older trade's menu: keep waiting
            rescue["waiting"] = False
            _paint_rescue(adv)

        # ── Exits: the page's one exits dialog (``fill_banner``), retitled
        # per trade.
        from pages import fill_banner as _fill_banner
        from pages.options import tos_exits as _tos_exits
        exits_dlg = _fill_banner.exits_dialog()

        @guard
        def _open_exits(e):
            row = e.args if isinstance(e.args, dict) else None
            spec = (row or {}).get("exits_spec")
            if not isinstance(spec, dict):
                return
            fills = (bus_client.read(FILLS_VIEW) or {}).get("fills")
            orders, price, source = _tos_exits.for_row(spec, fills)
            exits_dlg.show(f"Exits: {spec.get('title') or row.get('name') or ''}".strip(),
                           exits_lines(spec, price, source), orders)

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
                                tbl = kit.table(numeric_sorted(cols_, num_),
                                                row_key="row_id",
                                                numeric=num_)
                                tbl.classes(ACCOUNT_TABLE_CLASS)
                                keep_sort(tbl, sort_key(spec, g.get("account") or "Account"))
                                for field in TONED_FIELDS:
                                    tbl.add_slot(f"body-cell-{field}",
                                                 _PL_SLOT.format(field=field))
                                if spec == "OPTION":
                                    tbl.add_slot("body-cell-expiry", _EXPIRY_SLOT)
                                    tbl.add_slot("body-cell-strikes", _STRIKES_SLOT)
                                    tbl.add_slot("body-cell-verdict", _VERDICT_SLOT)
                                    tbl.add_slot("body-cell-rescue", _RESCUE_SLOT)
                                    tbl.on(RESCUE_EVENT, _open_rescue)
                                    tbl.on(REVIEW_EVENT, _open_review)
                                    tbl.on(EXITS_EVENT, _open_exits)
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
        ui.timer(1.0, _poll_rescue)
        ui.timer(1.0, _poll_review)
