"""Income Window — Tier-1 reader of ``cache:options:income``.

The 30-45 DTE premium-selling board: put credit spreads, call credit spreads,
the cash-secured put and covered calls against shares the paper account actually
holds, jointly ranked across the whole watchlist by
``handlers.publish_income``. Pure builders (columns / rows / status line) are
module-level and NiceGUI-free so they are unit-tested without a browser;
``render()`` mounts the table and version-polls the bus.

Tier-1: imports ONLY ``nicegui`` + ``bus_client`` + ``pages.*`` helpers. No
engine or service import, no direct database access, no Schwab call, and no
path glue into an app folder. (Spelled out in prose rather than with the module
names themselves — several guards in this suite grep page SOURCE for a banned
token, comments included, so naming one here would trip them.)

⚠ **The rows are HETEROGENEOUS and this module must not assume one shape.** An
adapted credit spread carries BOTH the flat ``short_strike``/``credit``/``rr_pct``
contract AND the normalized one; the natively-built ``SHORT_PUT`` carries only
the normalized shape. Every cell here therefore reads a field BOTH shapes have —
``legs`` / ``net_credit`` / ``capital`` / ``max_profit`` / ``breakevens`` — which
is what ``_normalize_credit`` and ``payoff_metrics`` agree on. Reaching for
``short_strike`` would render the two spreads and silently blank the single. See
the ``IncomeScan`` and ``ScanResult`` docstrings.

⚠ **Units.** ``credit`` on an adapted spread is PER-SHARE (0.60) while
``net_credit`` is PER-CONTRACT (60.00); the single has only the latter. Putting a
$0.60 row beside a $640 row on one board is exactly the mistake the per-share
field invites, so this page reads ``net_credit`` everywhere.

Built on the page kit (``pages/ui_kit.py``, the 2026-09-19 consistency
standard): the header line carries the title and the Updated stamp, the status
line carries counts only, and one region covers the table a publish replaces.
"""
from __future__ import annotations

import screen_names
import bus_client
import shell as _shell
from pages import copy as _copy  # the ONE copy (pages/copy.py)
from pages import fmt as _fmt    # the ONE numeric vocabulary (pages/fmt.py)
from pages import ui_kit as kit
from pages.view_watch import watch_view
from nicegui import run

from pages.ui_guard import guard_async

from . import handoff as _handoff
from . import scanner as _scanner
from . import strategy_table as _st
from .theme import TXT_NEUTRAL, TXT_POS

VIEW = "options:income"

# The ANSWER to one Open click — a separate view from the board, written on
# every outcome including a refusal. See ``handlers.CACHE_INCOME_OPEN``.
OPEN_RESULT_VIEW = "options:income_open"


# ── the side a reader picks on ──────────────────────────────────────────────
# Engine vocabulary ("PCS") names the builder; a board a human trades off names
# the position. Each known structure gets a fixed label; anything else falls
# through as its raw type rather than being mislabelled as one of them — which
# is why the covered call is listed here rather than left to that fallback, where
# it would render as the engine's own shouting identifier.
#
# That identifier is named ONCE, as a constant, because the two covered-call-only
# ratio columns below gate on it as well.
COVERED_CALL_TYPE = "COVERED_CALL"

SIDE_LABELS = {
    "PCS": "Put spread",
    "CCS": "Call spread",
    "SHORT_PUT": "Cash-secured put",
    COVERED_CALL_TYPE: "Covered call",
}


def side_label(row) -> str:
    """The tradeable name of a candidate's structure."""
    kind = (row or {}).get("type") or ""
    return SIDE_LABELS.get(kind, str(kind))


# ── the earnings check ──────────────────────────────────────────────────────
# ``shared.earnings.coverage``'s three-state vocabulary, rendered as three states
# rather than reduced to a boolean. A row that SURVIVED the gate and carries
# ``upcoming`` has its report AFTER this expiration (``check_earnings_conflict``
# drops the straddling ones), so "After expiry" is a statement of fact, not a
# warning.
#
# ⚠ ``not_listed`` is the COMMON case, not an edge one: most checkouts have no
# Alpha Vantage key, so every row reads it. It must say "unknown" — the check did
# not run — without reading as an alarm, because a board painted entirely amber
# trains the reader to ignore the column. Hence the neutral class.
EARNINGS_LABEL = {
    "upcoming": "After expiry",
    "none_scheduled": "None scheduled",
    "not_listed": "Not checked",
}
EARNINGS_CLASS = {
    "upcoming": TXT_POS,
    "none_scheduled": TXT_POS,
    "not_listed": TXT_NEUTRAL,
}
# Absence of the stamp is absence of the check — never the cleared label. That
# fail-open shape is precisely what the three-state vocabulary exists to refuse.
_EARNINGS_UNKNOWN = (_fmt.NO_READING, TXT_NEUTRAL)


def earnings_display(status):
    """``(label, Tailwind class)`` for an ``earnings_status`` value."""
    if status in EARNINGS_LABEL:
        return EARNINGS_LABEL[status], EARNINGS_CLASS[status]
    return _EARNINGS_UNKNOWN


# ── cells ───────────────────────────────────────────────────────────────────

def return_on_capital(row):
    """``max_profit / capital`` as a percent, or None when either is unread.

    This is the column that makes the board comparable at all: a $60 credit
    against $441 of spread risk and a $640 credit against $39,361 of collateral
    are not comparable as dollars. ``num`` (not ``float_or``) on both, because
    a NaN capital reaching ``max_profit / capital`` would produce a NaN percent
    that formats and sorts — and a zero capital must not divide.
    """
    profit = _fmt.num((row or {}).get("max_profit"))
    capital = _fmt.num((row or {}).get("capital"))
    if profit is None or capital is None or capital <= 0:
        return None
    return profit / capital * 100.0


def _roc_text(row) -> str:
    pct = return_on_capital(row)
    return _fmt.pct(pct)


# ── the two covered-call ratios ─────────────────────────────────────────────
# The design doc calls these "the two numbers that actually decide a covered
# call", and they are the two a Return-on-capital column cannot stand in for:
# yield on cost says what the premium alone pays on the money already sunk in
# the shares, and total return if called adds the capital gain up to the strike,
# which is the outcome the trade is actually written for. A 0.4% yield at a
# strike 12% above basis and a 2% yield at a strike 0.5% above it rank opposite
# ways depending on which of the two you read.
#
# ⚠ **Gated on the STRUCTURE, not merely on the field reading.** A put spread, a
# call spread and a cash-secured put own no shares, so neither ratio has a
# denominator; ``compute`` emits them only on covered rows today, but a stray
# value stamped on a spread would render here as a return on stock nobody holds.
#
# ⚠ **The payload carries FRACTIONS** (0.0168), not percents — ``yield_on_cost``
# and ``total_return_if_called`` both divide by ``cost_basis * 100``. Rendering
# them raw would put 0.02 beside a 17.5% column and read as a rounding error.

def _covered_ratio_text(row, field) -> str:
    """A covered-call ratio as a percent, or a dash for any other structure."""
    row = row or {}
    if (row.get("type") or "") != COVERED_CALL_TYPE:
        return _fmt.NO_READING
    # ``num`` (not ``float_or``): a NaN would format as "nan%" and a plausible
    # 0.00% would sort among real readings on a column a reader ranks on.
    v = _fmt.num(row.get(field))
    return _fmt.NO_READING if v is None else f"{v * 100.0:.2f}%"


def _dte_text(row) -> str:
    """DTE as a whole number. An absent horizon is a dash — this window IS a
    horizon, so a blank one is a fact worth showing rather than a 0."""
    dte = _fmt.num((row or {}).get("dte"))
    return _fmt.NO_READING if dte is None else f"{dte:.0f}"


def _expiry_text(row) -> str:
    exp = (row or {}).get("expiration")
    return _fmt.expiry(exp)


def candidate_rows(candidates):
    """Display rows for the income board, in the order the service ranked them.

    **Deliberately not re-sorted.** ``handlers._income_rank`` already orders the
    merged board by composite score with an absent/NaN score pinned LAST, and
    says why: a non-reading must never sort to the top of a board a human picks a
    trade from. Re-sorting here would duplicate that rule at best and quietly
    contradict it at worst; the table's own column headers stay click-sortable.
    """
    rows = []
    for c in candidates or []:
        c = c or {}
        earn_label, earn_class = earnings_display(c.get("earnings_status"))
        score = c.get("composite_score")
        rows.append({
            "id": c.get("id"),
            "symbol": c.get("symbol") or "",
            "side": side_label(c),
            # From ``legs``, the ONLY strike source both shapes carry.
            "legs": _st.legs_summary(c.get("legs")),
            "expiration": _expiry_text(c),
            "dte": _dte_text(c),
            # Per-CONTRACT dollars on every row — see the module docstring.
            "credit": _fmt.fixed(c.get("net_credit")),
            "capital": _fmt.fixed(c.get("capital")),
            "roc": _roc_text(c),
            # Covered calls only — a dash on every other structure.
            "yield_on_cost": _covered_ratio_text(c, "yield_on_cost"),
            "total_return_if_called": _covered_ratio_text(
                c, "total_return_if_called"),
            "pop": _fmt.fixed(c.get("pop_pct")),
            "breakeven": _st.breakeven_text(c),
            "earnings": earn_label,
            "_earnings_class": earn_class,
            "score": score,
            "_score_class": _scanner.score_zone_class(score),
            # Gates the per-row Open button. Only the two single-leg products
            # can go into the paper ACCOUNT; the spreads have the ledger route
            # instead. Absent reads as falsy → no button, which fails safe.
            "_allow_open": _handoff.income_openable(c),
        })
    return rows


def income_columns(actions=True):
    """``ui.table`` column defs. Each label names the READING, not the field.

    "Capital" is the cash actually committed — for a defined-risk spread that is
    its max loss, for a cash-secured put the full collateral — so the two shapes
    share one honest column instead of a "Max loss" that means different things
    on adjacent rows.

    ⚠ **"Return on capital" and "Total return if called" are NOT duplicates, and
    the next reader of this file will think they are.** On a covered call they
    land within a few hundredths of each other, because ``capital`` IS the cost
    basis there — but Return on capital is net of the opening commission and
    Total return if called is gross, and Return on capital is the only one of the
    two that the other three structures have at all. Deleting either loses a
    column somebody ranks on.
    """
    spec = [
        ("symbol", "Symbol"), ("side", "Side"), ("legs", "Strikes"),
        ("expiration", "Expiry"), ("dte", "DTE"),
        ("credit", "Credit $"), ("capital", "Capital $"),
        ("roc", "Return on capital"),
        ("yield_on_cost", "Yield on cost"),
        ("total_return_if_called", "Total return if called"),
        ("pop", "PoP %"),
        ("breakeven", "Breakeven"), ("earnings", "Earnings"),
        ("score", "Score"),
    ]
    cols = [{"name": f, "label": l, "field": f, "sortable": True, "align": "left"}
            for f, l in spec]
    # The action column. Unlabelled, centred and NOT sortable — the cell holds a
    # button, not a reading — spelled exactly as every other signal table in
    # this app spells it (captured / paper / scanner / strategy_table).
    # ``actions=False`` (the website) leaves it out with the button it holds.
    if actions:
        cols.append({"name": "actions", "label": "", "field": "actions",
                     "align": "center"})
    return cols


# ── the answer to a click ───────────────────────────────────────────────────
# Three outcomes, three tones. A refusal is a WARNING, not an error: "the
# account has $8,000 and this needs $10,000" is the system working, and painting
# it red would train the reader to read a rule as a fault. Only a genuine
# failure of the open is negative.
_OPEN_RESULT_TONE = {
    "opened": "positive",
    "rejected": "warning",
    "error": "negative",
}
# Neither a sentence the service wrote nor a status we know — say that, rather
# than inventing an outcome for a payload shape we cannot read.
OPEN_RESULT_UNKNOWN = "The paper account gave no answer to that request."


def open_result_display(payload):
    """``(message, notify type)`` for an ``income_open`` result, or None.

    None for an empty payload: a cold view is not an outcome, and toasting one
    on page build would report a click nobody made. The ``message`` is the
    service's own sentence — it is the only place that knows the numbers behind
    the refusal (what the collateral was, what the account held), so restating
    it page-side could only make it less true.
    """
    p = payload or {}
    if not p:
        return None
    status = str(p.get("status") or "").strip().lower()
    message = str(p.get("message") or "").strip()
    return (message or OPEN_RESULT_UNKNOWN,
            _OPEN_RESULT_TONE.get(status, "warning"))


def status_text(payload) -> str:
    """The status line — THREE states, not two. COUNTS ONLY.

    ⚠ ``WAITING_OPTIONS`` is for a feed that has published NOTHING. A pass that
    ran and found nothing is a healthy once-daily scan of a market with no
    qualifying premium in it, and wording the two the same would report that as
    an outage. So the empty-board line names what was actually scanned, which is
    also the only way a reader can tell "23 symbols, none qualified" from "the
    watchlist failed to load".

    ⚠ **No clock.** This line used to end "scanned 8:35 AM" off the payload's own
    ``ts``. The header's Updated stamp reads the view's ``:ts`` side key — the
    time the publisher last confirmed the view current — so two clocks a few
    pixels apart could disagree about one board. The header owns the time; the
    ``_short_ts`` helper that formatted it went with the sentence.
    """
    p = payload or {}
    if not p:
        return _copy.WAITING_OPTIONS

    n = len(p.get("candidates") or [])
    scanned = _fmt.num(p.get("scanned_symbols"))
    # ``scanned_symbols`` is what was ATTEMPTED (publish_income's own words), so
    # it is the honest denominator even when most symbols errored.
    scanned_txt = ("across {:.0f} symbol{}".format(scanned, "" if scanned == 1 else "s")
                   if scanned is not None else "")

    if n:
        parts = [f"{n} candidate" + ("" if n == 1 else "s")]
    else:
        # Never a bare "0 candidates" — that reads as a broken scan.
        parts = ["Nothing cleared the 30-45 day income window"]
    if scanned_txt:
        parts[0] = f"{parts[0]} {scanned_txt}"

    # The volatility floor (gap assessment B2) refuses to SELL premium below the
    # window's IV-rank minimum, and on a low-IV day it can empty the board on its
    # own. Named here for the same reason the empty-board line above exists: a
    # short board and a quiet tape are different facts, and the reader cannot tell
    # them apart from the row count. The rest of the app's refusals of this kind
    # leave no UI trace at all (see the concentration caps), which is precisely
    # what makes "a good signal that never appeared" hard to diagnose.
    vol_dropped = _fmt.num(p.get("vol_filtered")) or 0
    if vol_dropped:
        parts.append(f"{vol_dropped:.0f} too cheap to sell")

    # A whole-watchlist outage would otherwise look exactly like a quiet tape.
    n_err = len(p.get("errors") or [])
    if n_err:
        parts.append(f"{n_err} symbol{'' if n_err == 1 else 's'} failed")
    return " · ".join(parts)


# ── colored-cell slots: each binds a stamped ``_*_class`` field via ``:class``.
# Tailwind-first — no inline style, and no Vue style binding (which the
# test_no_inline_style guard greps this source for, comments included).
_EARNINGS_SLOT = r'''
  <q-td :props="props">
    <span :class="props.row._earnings_class">{{ props.value }}</span>
  </q-td>
'''
_SCORE_SLOT = r'''
  <q-td :props="props">
    <q-badge :class="props.row._score_class + ' text-[#111]'" :label="props.value ?? '—'"/>
  </q-td>
'''


def render():
    """Build the Income page body: the ranked 30-45 DTE board, repainting when
    ``cache:options:income`` publishes.

    The scan itself is a once-daily service slot, so there is no Refresh here —
    the page's job is to present this morning's board and say when it was taken.
    The one action is per row: opening a cash-secured put or a covered call into
    the paper ACCOUNT, which is the only route this app has into a share lot.
    """
    # No description line: the standard keeps the body to the header, the status
    # line and the board. What it said — what this window screens, that the scan
    # is once a morning, and what the wallet button does — lives in the page
    # help (``page_help.HELP_MD["/options/income"]``), where it can be read at
    # length instead of skimmed once.
    # The WEBSITE's build is read-only: no open-in-account button, and the
    # answer to the owner's clicks (options:income_open) is never read there.
    _may_enqueue = _shell.may_enqueue()
    with kit.page():
        kit.tour_mark(kit.header(screen_names.name("/options/income"), view=VIEW).row,
                      "income-header")
        status = kit.tour_mark(kit.status_line(_copy.WAITING_OPTIONS), "income-status")
        # Until the first payload lands, an empty grid is indistinguishable from
        # "nothing qualified today" — which is a real and common outcome here.
        board = kit.region("Loading the board…")
        kit.tour_mark(board.outer, "income-table")
        with board.content:
            table = kit.table(income_columns(actions=_may_enqueue), numeric=(
                "dte", "credit", "capital", "roc", "yield_on_cost",
                "total_return_if_called", "pop", "breakeven", "score"))
        table.add_slot("body-cell-earnings", _EARNINGS_SLOT)
        table.add_slot("body-cell-score", _SCORE_SLOT)

    # The display rows carry formatted strings; the service needs the numbers.
    # Rebuilt on every paint so a click can never send a candidate the board no
    # longer shows.
    raw_by_id: dict = {}
    if _may_enqueue:
        _handoff.add_income_row_actions(
            table, lambda r: raw_by_id.get((r or {}).get("id")))

    def _paint(payload):
        candidates = (payload or {}).get("candidates") or []
        raw_by_id.clear()
        raw_by_id.update({c.get("id"): c for c in candidates if (c or {}).get("id")})
        table.rows = candidate_rows(candidates)
        table.update()
        status.text = status_text(payload)
        board.busy.hide()

    @guard_async
    async def _reread():
        # The bus read is blocking; keep it off the event loop (house pattern).
        _paint(await run.io_bound(bus_client.read, VIEW))

    @guard_async
    async def _open_result():
        shown = open_result_display(await run.io_bound(bus_client.read,
                                                      OPEN_RESULT_VIEW))
        if shown is not None:
            message, tone = shown
            # The kit's four kinds, from the three Quasar types this page's
            # outcome map already speaks. A refusal stays a WARNING — the kit
            # gives warn and error the longer life a refusal naming two dollar
            # amounts needs to be read.
            kit.toast({"positive": "ok", "warning": "warn",
                       "negative": "error"}.get(tone, "info"), message)

    payload = bus_client.read(VIEW)
    if payload:
        _paint(payload)
    else:
        board.busy.show()
    # One line for the version-gated repaint idiom: seeds the current version, so
    # the first tick does not fire, and a cold view still fills in on first publish.
    watch_view(VIEW, _reread)
    # The same idiom for the answer to a click. Seeding matters MORE here: the
    # result view outlives the click that wrote it, so without the seed every
    # navigation back to this page would re-toast the last outcome as if it had
    # just happened.
    if _may_enqueue:
        watch_view(OPEN_RESULT_VIEW, _open_result)
