"""Paper Trades page (Tier-3 reader).

Lists the paper-trade ledger with the shared Trade detail panel. This page holds
**no engine/proxy/DB call**: the ledger read and the close/delete/delete-all/
analyze actions live in
``services/options_svc/compute`` + ``handlers``; the service writes the ledger
view under ``cache:options:paper_trades`` and re-publishes it after every action.
This page only **reads** that payload and formats it, and enqueues commands
(``paper_reload`` / ``paper_close`` / ``paper_delete`` / ``paper_delete_closed`` /
``paper_analyze``) onto the Redis bus.

A fetch-free version-poll ``ui.timer`` repaints the ledger when its bus cache
version changes; a second watch on ``options:paper_analyze`` fills the Analyze
dialog when its result lands. Graceful-empty when the service is cold.

Built on the page kit (``pages/ui_kit.py``, the 2026-09-19 consistency
standard): the header line carries the Updated stamp and the page actions, the
selected trade's buttons live in the detail panel's footer, and every delete
asks first. Dialogs stay client-side (input collection only).
"""
import screen_names
import bus_client
import shell as _shell
# Values stored as text are read; NaN, the infinities and a bool are not (a
# NaN max loss reached the detail panel - tests/test_bad_numbers_money_pages.py).
from shared.numeric import parsed_finite as _num
from pages import fmt as _fmt
from pages.fmt import round_or_none as _round  # the ONE copy (pages/fmt.py)
from pages import ui_kit as kit
from nicegui import run, ui

from pages.ui_guard import guard, guard_async

from . import detail, exit_columns, handoff
from .rescue import rescue_highlight
from .theme import BADGE_ACCENT, BADGE_MUTED, CARD, MUTED
from .theme import NEG_HEX, NEUTRAL_HEX, POS_HEX, WARN_HEX

# rescue_state values that mark a trade at-risk (tested/critical). The manage-cycle
# rescue overlay tags the paper *account* positions view; the paper-trades ledger
# this page renders carries no rescue_state in the common case, so this highlight
# is a safe no-op unless a trade row is explicitly flagged.
#
# The page's own ``PAPER_CSS`` went with the 2026-09-19 page-kit migration: the
# shell's app-wide ``TABLE_CSS`` already gives every table a sticky header over a
# bounded scrolling body, and the kit's table carries the dense/flat props.

# Right-aligned columns (the kit aligns numbers right, words left).
_NUMERIC = ("quantity", "entry_credit_total", "max_loss_total", "pnl") + exit_columns.NUMERIC


def paper_columns():
    # trade_id is kept on each row (row_key + internal lookups) but is NOT a
    # visible column — it's an internal id, not trader-facing.
    # Each label names the READING.
    #
    # WARNING: "Entry", not "Credit". ``entry_credit_total`` stores a DEBIT
    # trade's debit as a NEGATIVE credit, so "Credit" contradicted the sign in
    # the cell for half the book. Under "Entry" the sign carries credit-vs-debit,
    # which is what it was already doing - and it is /desk's word for this same
    # quantity.
    #
    # That name was taken by ``entry_time``, which is now "Opened" - the better
    # word for a timestamp regardless. The rename is therefore a SWAP: a reader
    # who knows the old layout sees "Entry" move from a time to a price.
    #
    # WARNING: "P/L" is NOT renamed to /desk's "OPEN P/L". ``trade_pnl`` returns
    # REALIZED for a closed trade, so half these rows are not open at all.
    #
    # "Strategy" and "Contracts" are spelled out where /desk keeps STRAT and QTY:
    # that grid's floors are label-bound and the words would clip it at the
    # 1920px it is read at. A width concession there, not the app's word for the
    # concept - see test_the_two_labels_the_desk_cannot_fit_are_spelled_out_here.
    spec = [
        ("symbol", "Symbol"), ("strategy", "Strategy"),
        ("strikes", "Strikes"), ("expiration", "Expiry"),
        ("quantity", "Contracts"), ("entry_credit_total", "Entry"),
        ("max_loss_total", "Max loss"), ("pnl", "P/L"),
        ("status", "Status"), ("entry_time", "Opened"),
    ]
    # No ``actions`` column: the selected trade's buttons live in the detail
    # panel's footer (the 2026-09-19 standard), so nothing acts on an unselected
    # row and the icon column's width goes back to the data.
    cols = [{"name": f, "label": lbl, "field": f, "sortable": True, "align": "left"}
            for f, lbl in spec]
    # Stop, Stop rule and Target sit right after P/L, which they are levels of.
    at = next(i for i, c in enumerate(cols) if c["name"] == "pnl") + 1
    return cols[:at] + exit_columns.columns() + cols[at:]


# P/L cell colors (green profit / red loss / grey flat-or-unknown).
# The theme's one pair (audit UI-02); these were Material's old defaults.
PNL_GREEN, PNL_RED, PNL_NEUTRAL, PNL_AMBER = POS_HEX, NEG_HEX, NEUTRAL_HEX, WARN_HEX

# Verdict action → chip color for the Analyze popup.
_VERDICT_COLORS = {"TAKE PROFIT": PNL_GREEN, "HOLD": PNL_AMBER,
                   "CLOSE": PNL_RED, "EXPIRED": PNL_NEUTRAL}


def verdict_color(action):
    """Chip color for an Analyze verdict action (green take-profit / amber hold /
    red close / grey otherwise)."""
    return _VERDICT_COLORS.get((action or "").strip().upper(), PNL_NEUTRAL)


def verdict_class(action):
    """Tailwind ``bg-[<hex>]`` chip class for an Analyze verdict (mirrors
    ``verdict_color``)."""
    return f"bg-[{verdict_color(action)}]"


def analyze_popup_rows(res):
    """[(label, text, color), ...] metric rows for the Analyze popup, built from the
    enriched ``paper_analyze`` result's ``metrics`` block. Skips absent metrics so
    the popup only shows what's actually available."""
    m = (res or {}).get("metrics") or {}
    rows = []
    pnl = m.get("unrealized_pnl")
    if isinstance(pnl, (int, float)):
        rows.append(("Unrealized P/L", f"{pnl:+,.2f}", pnl_color(pnl)))
    pct = m.get("unrealized_pnl_pct")
    if isinstance(pct, (int, float)):
        rows.append(("% of max profit", _fmt.pct(pct, signed=True), PNL_NEUTRAL))
    und = m.get("underlying_now")
    if isinstance(und, (int, float)):
        rows.append(("Current price", f"{und:,.2f}", PNL_NEUTRAL))
    dte = m.get("dte_remaining")
    if dte is not None:
        rows.append(("DTE remaining", str(dte), PNL_NEUTRAL))
    tgt = m.get("target_pct")
    if isinstance(tgt, (int, float)):
        rows.append(("Profit target", _fmt.pct(tgt), PNL_NEUTRAL))
    be = m.get("breakeven")
    if isinstance(be, (int, float)):
        rows.append(("Breakeven", f"{be:,.2f}", PNL_NEUTRAL))
    return rows


def pnl_color(v):
    """Hex color for a P/L value: green > 0, red < 0, grey for 0 / None."""
    if not isinstance(v, (int, float)) or v == 0:
        return PNL_NEUTRAL
    return PNL_GREEN if v > 0 else PNL_RED


def pnl_class(v):
    """Tailwind ``text-[<hex>]`` class for a P/L value (green / red / grey-neutral).

    Note paper's neutral is the theme's grey ``NEUTRAL_HEX`` (NOT '' like captured) — so 0 / None
    always carries a class. Mirrors ``pnl_color``."""
    return f"text-[{pnl_color(v)}]"


def status_badge_class(status):
    """Deep Slate status-badge token: OPEN → blue-accent pill, everything else
    (EXPIRED / CLOSED) → muted grey pill."""
    return BADGE_ACCENT if (status or "").upper() == "OPEN" else BADGE_MUTED


def trade_pnl(t):
    """Display P/L for a ledger trade: realized when closed, live unrealized when
    OPEN (attached by the service's reprice). None when unavailable (e.g. an open
    trade not yet repriced / off-hours with no live chain)."""
    t = t or {}
    v = t.get("unrealized_pnl") if (t.get("status") or "").upper() == "OPEN" \
        else t.get("realized_pnl")
    return v if isinstance(v, (int, float)) else None


def _legs_text(legs):
    """Compact leg string for a DEBIT/legs trade, e.g. ``L 450C`` or ``L 100C / S 105C``.

    IS the swing table's ``strategy_table.legs_summary`` rather than a mirror of
    it: the ledger stores legs in the same ``{kind, side, strike, qty}`` shape.
    The mirror this replaced ignored ``qty``, so a butterfly - the first ledger
    debit with a two-lot body - read ``L 95.0C / S 100.0C / L 105.0C``, a call
    spread with a stray short call, where the Finder shows ``S 2×100C``."""
    from .strategy_table import legs_summary
    return legs_summary(legs)


def _strikes(t):
    if t.get("strategy") == "IC":
        k = _fmt.strike_text
        return (f"P {k(t.get('short_strike'))}/{k(t.get('long_strike'))} "
                f"C {k(t.get('call_short'))}/{k(t.get('call_long'))}")
    if t.get("direction") == "DEBIT" and t.get("legs"):
        return _legs_text(t["legs"])
    sk, lk = t.get("short_strike"), t.get("long_strike")
    return (f"{_fmt.strike_text(sk)}/{_fmt.strike_text(lk)}"
            if sk is not None else "—")


# Trade-idea rows: the hourly idea's booked trade, tracked in this ledger beside
# the operator's own. Identified by ``source`` and nothing else; the page reads
# the field, it imports no engine to ask.
IDEA_TAG = "Trade idea"
# A fixed class for the tag (a finite state maps to a fixed class, never a built one).
IDEA_TAG_CLASS = "bg-amber-400/15 text-amber-300 rounded-[6px]"
# The daily SPY condor's rows (``source == "daily_condor"``): booked each morning,
# past the caps, and closed by their own cycle. Neither the operator's trade nor an
# idea; they sit in the Trades frame with the operator's own.
CONDOR_TAG = "SPY condor"
CONDOR_TAG_CLASS = "bg-sky-400/15 text-sky-300 rounded-[6px]"
# A quality-triggered idea booked IN SHADOW (``source == "idea_shadow"``): never
# posted, measured against the hourly ideas. They have a frame of their own.
SHADOW_TAG = "Shadow idea"
SHADOW_TAG_CLASS = "bg-violet-400/15 text-violet-300 rounded-[6px]"
# The vetted shadow pick (``source == "idea_vetted"``): the hourly picker with the
# market-context rules applied, booked in shadow and never posted. It sits in the
# shadow frame beside the quality-triggered shadow ideas.
VETTED_TAG = "Vetted idea"
VETTED_TAG_CLASS = "bg-amber-400/15 text-amber-300 rounded-[6px]"
_TAGS = {"trade_idea": (IDEA_TAG, IDEA_TAG_CLASS),
         "daily_condor": (CONDOR_TAG, CONDOR_TAG_CLASS),
         "idea_shadow": (SHADOW_TAG, SHADOW_TAG_CLASS),
         "idea_vetted": (VETTED_TAG, VETTED_TAG_CLASS)}

DELETE_BODY = "It leaves the ledger for good."
DELETE_IDEA_BODY = ("It leaves the ledger for good, and the trade drops out of the "
                    "weekly review of trade ideas.")
DELETE_CLOSED_BODY = ("Their realized P/L leaves the ledger, and the deployment cap's "
                      "equity moves with it. Closed trade ideas and SPY condors leave "
                      "this list too, but are kept: the ideas for the weekly review "
                      "and the end-of-day report, the condors as their record.")


def is_idea(t):
    """True for a trade-idea row. PURE; ``source`` is the only signal."""
    return (t or {}).get("source") == "trade_idea"


def tag_of(t):
    """``(tag, tag class)`` for a row: the idea's, the condor's, or ``("", "")`` for
    the operator's own trade. PURE; ``source`` is the only signal."""
    return _TAGS.get((t or {}).get("source"), ("", ""))


def on_ledger(trades):
    """The trades this page lists: all but the closed trade ideas "Delete all
    closed" cleared (``cleared_at`` set). They stay in the cached view, which the
    weekly review and /eod still read. PURE."""
    return [t for t in trades or [] if not (t or {}).get("cleared_at")]


def delete_body(t):
    """The per-row Delete confirm's sentence: an idea row says what it costs."""
    return DELETE_IDEA_BODY if is_idea(t) else DELETE_BODY


# ── the frames: the trade ideas and the shadow ideas each get their own ──────
# One table per frame, in this order: the operator's own trades (and the SPY
# condor, and any source this page does not know), then the trade ideas, then
# the shadow ideas. A frame is keyed by the row's tag, the one signal ``tag_of``
# already reads.
FRAME_TRADES, FRAME_IDEAS, FRAME_SHADOW = "trades", "ideas", "shadow"
FRAMES = ((FRAME_TRADES, "Trades"), (FRAME_IDEAS, "Trade ideas"),
          (FRAME_SHADOW, "Shadow ideas"))
_FRAME_OF_TAG = {IDEA_TAG: FRAME_IDEAS, SHADOW_TAG: FRAME_SHADOW,
                 VETTED_TAG: FRAME_SHADOW}


def frame_of(tag):
    """The frame a row wearing ``tag`` sits in. PURE."""
    return _FRAME_OF_TAG.get(tag, FRAME_TRADES)


def frame_rows(rows):
    """``{frame: rows}`` for every frame, in ``FRAMES`` order. PURE; a row keeps
    the order it came in (newest first from ``paper_rows``)."""
    out = {key: [] for key, _ in FRAMES}
    for r in rows or []:
        out[frame_of(r.get("tag"))].append(r)
    return out


def shown_frames(groups):
    """The frames to show: each one holding a row. With none holding a row the
    Trades frame alone stays, so the empty table says there is nothing. PURE."""
    shown = {key for key, rows in (groups or {}).items() if rows}
    return shown or {FRAME_TRADES}


def paper_rows(trades):
    rows = []
    for t in trades or []:
        pnl = trade_pnl(t)
        tag, tag_class = tag_of(t)
        rows.append({
            "id": t.get("trade_id"),
            "trade_id": t.get("trade_id"),
            "symbol": t.get("symbol", ""),
            "strategy": t.get("strategy", ""),
            "strikes": _strikes(t),
            "expiration": _fmt.expiry_with_days(t.get("expiration", "")),
            "quantity": t.get("quantity"),
            "entry_credit_total": _round(t.get("entry_credit_total")),
            "max_loss_total": _round(t.get("max_loss_total")),
            "pnl": _round(pnl),
            "_pnl_class": pnl_class(pnl),
            **exit_columns.cells(t),
            "status": t.get("status", ""),
            "_status_class": status_badge_class(t.get("status")),
            "_tag_class": tag_class,
            "tag": tag,
            # Trim to seconds and show "YYYY-MM-DD HH:MM:SS" (drop the ISO 'T').
            "entry_time": (t.get("entry_time") or "")[:19].replace("T", " "),
            # At-risk rescue tint (left border on the symbol cell). Safe no-op
            # ('') when the trade carries no rescue_state (the usual case).
            "_rescue_class": rescue_highlight(t.get("rescue_state"), t.get("heat")),
        })
    # Newest trades on top by default (entry_time is a sortable ISO string; rows
    # with no time sort last). The columns stay click-sortable from here.
    rows.sort(key=lambda r: r.get("entry_time") or "", reverse=True)
    return rows


def ledger_status(trades, live=False):
    """The status line: how many trades on the ledger, how many open, and
    whether their P/L is live. PURE. Blank for no trades - the empty table
    says that."""
    trades = list(trades or [])
    if not trades:
        return ""
    n = len(trades)
    open_n = sum(1 for t in trades if str(t.get("status") or "").upper() == "OPEN")
    text = f"{n} trade{'s' if n != 1 else ''} · {open_n} open"
    return f"{text} · {LIVE_NOTE}" if live and open_n else text


# ── live marks (cache:options:paper_live) ─────────────────────────────────────
# In the regular session the service marks the open trades from the option
# stream every few seconds (services/options_svc/ledger_live.py) and publishes
# just those marks, so the whole Ledger view is not re-sent every few seconds.
LIVE_VIEW = "options:paper_live"
LIVE_NOTE = "open P/L live from the option stream"


def live_marks(payload) -> dict:
    """``{trade_id: total P/L}`` from the live view: only real numbers (a bool is
    not one). PURE. An empty or missing view is ``{}``: the page shows the
    Ledger view's own figures, as it did before live marks."""
    marks = (payload or {}).get("marks") if isinstance(payload, dict) else None
    out = {}
    for tid, m in (marks or {}).items() if isinstance(marks, dict) else ():
        v = m.get("unrealized_pnl") if isinstance(m, dict) else None
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            out[tid] = v
    return out


def apply_live(trades, marks):
    """``trades`` with each OPEN row's ``unrealized_pnl`` taken from ``marks``
    where it has one. PURE: the rows are copied, never changed, because the
    cached view's rows are shared with the next repaint."""
    if not marks:
        return list(trades or [])
    out = []
    for t in trades or []:
        tid = (t or {}).get("trade_id")
        if str((t or {}).get("status") or "").upper() == "OPEN" and tid in marks:
            t = {**t, "unrealized_pnl": marks[tid]}
        out.append(t)
    return out


# ── the P/L summary under the ledger: one row per account ────────────────────
# The operator's own trades first, then the self-managed books in the order the
# tags are declared. A source this page does not know reads as the operator's own,
# exactly as ``tag_of`` already treats it.
MINE_ACCOUNT = "My trades"
TOTAL_ACCOUNT = "Total"
SUMMARY_ACCOUNTS = (MINE_ACCOUNT, IDEA_TAG, CONDOR_TAG, SHADOW_TAG, VETTED_TAG)
_SUMMARY_NUMERIC = ("trades", "open", "closed", "realized", "unrealized", "total",
                    "win_rate")
_SUMMARY_PNL = ("realized", "unrealized", "total")


def summary_columns():
    """The summary table's columns. "Open P/L" is the live figure on OPEN trades
    only, "Realized" the booked figure on the closed ones; the ledger's own "P/L"
    column mixes the two by row, which is why it is not one of these names."""
    spec = [("account", "Account"), ("trades", "Trades"), ("open", "Open"),
            ("closed", "Closed"), ("realized", "Realized P/L"),
            ("unrealized", "Open P/L"), ("total", "Total P/L"),
            ("win_rate", "Win rate")]
    return [{"name": f, "label": lbl, "field": f, "sortable": False, "align": "left"}
            for f, lbl in spec]


def _sum_or_none(values):
    """The sum of the figures that EXIST, or None when none does: a missing
    reading is never a zero."""
    got = [v for v in values if isinstance(v, (int, float))]
    return round(sum(got), 2) if got else None


def _summary_row(account, trades):
    is_open = [str(t.get("status") or "").upper() == "OPEN" for t in trades]
    open_t = [t for t, o in zip(trades, is_open) if o]
    closed_t = [t for t, o in zip(trades, is_open) if not o]
    realized = _sum_or_none(trade_pnl(t) for t in closed_t)
    unrealized = _sum_or_none(trade_pnl(t) for t in open_t)
    total = _sum_or_none((realized, unrealized))
    graded = [trade_pnl(t) for t in closed_t if trade_pnl(t) is not None]
    win_rate = (100.0 * sum(1 for v in graded if v > 0) / len(graded)
                if graded else None)
    return {
        "id": account, "account": account, "trades": len(trades),
        "open": len(open_t), "closed": len(closed_t),
        "realized": realized, "unrealized": unrealized, "total": total,
        "win_rate": round(win_rate, 2) if win_rate is not None else None,
        "unpriced": sum(1 for t in open_t if trade_pnl(t) is None),
        **{f"_{k}_class": pnl_class(v) for k, v in
           (("realized", realized), ("unrealized", unrealized), ("total", total))},
        "_row_class": "font-semibold" if account == TOTAL_ACCOUNT else "",
    }


def pnl_summary(trades):
    """One row per account (My trades, Trade idea, SPY condor, Shadow idea, Vetted idea), in
    that order, plus a Total row when there is more than one. PURE. An account
    with no trade on the ledger has no row; no trade at all is an empty list.
    Realized sums the closed (and expired) trades, Open P/L the open ones that
    carry a live mark; an unpriced open trade is counted in ``unpriced``, never
    as zero. Win rate is the share of closed trades with a realized figure that
    made money."""
    groups = {a: [] for a in SUMMARY_ACCOUNTS}
    for t in trades or []:
        groups[tag_of(t)[0] or MINE_ACCOUNT].append(t)
    rows = [_summary_row(a, ts) for a, ts in groups.items() if ts]
    if len(rows) > 1:
        rows.append(_summary_row(TOTAL_ACCOUNT,
                                 [t for ts in groups.values() for t in ts]))
    return rows


def pnl_summary_note(rows):
    """The line under the summary when an open trade has no live mark yet: its
    P/L is left out of Open P/L rather than read as zero. Blank otherwise."""
    rows = rows or []
    n = (rows[-1] if rows else {}).get("unpriced") or 0
    if not n:
        return ""
    return (f"{n} open trade{'s' if n != 1 else ''} not yet priced "
            f"{'is' if n == 1 else 'are'} left out of Open P/L.")


def dte_from_expiration(exp):
    """Days from today to the expiration ISO date; None if unparseable.

    Public: the Desk and the Symbol Dossier read their DTE through it, so one
    calendar answers for every page that prints a position's countdown."""
    try:
        import datetime as dt
        return (dt.date.fromisoformat(str(exp)[:10]) - dt.date.today()).days
    except (TypeError, ValueError):
        return None


# The name this module's own callers (and test_desk) have always used.
_dte_from_expiration = dte_from_expiration


def _max_loss_per_share(t):
    """The trade's max loss in PER-SHARE dollars, matching ``entry_credit``.

    The ledger writer (``options-scanner``'s ``create_paper_trade``) persists BOTH
    ``max_loss_per`` (per share) and ``max_loss_total`` (``max_loss * quantity *
    100``, the whole position). Reading the total while ``entry_credit`` is per
    share displayed a per-share credit beside a whole-position max loss -- a
    mismatch that scales with quantity.

    ``max_loss_per`` is a real persisted column and is the EXACT value, so it is
    the primary source; ``max_loss`` is honoured next for callers that synthesize
    a trade-shaped dict by hand instead of loading a ledger row. Dividing the
    total back down is only a fallback for a row carrying neither, and it needs
    ``quantity`` -- absent that, return None rather than a figure wrong by a
    factor of the position size.
    """
    for key in ("max_loss_per", "max_loss"):
        direct = _num(t.get(key))
        if direct is not None:
            return direct
    total = _num(t.get("max_loss_total"))
    qty = _num(t.get("quantity"))
    if total is None or not qty:
        return None
    return round(total / (qty * 100.0), 4)


def synth_from_trade(trade):
    """Detail-panel signal dict from a paper-trade dict.

    Maps the calculated fields the trade ALREADY stores (breakeven [stored as a
    string, passed through verbatim], the entry greeks, underlying, width) — which the detail panel reads
    — plus live DTE from the expiration and a delta-approximation PoP. Fields the
    trade never captured at entry (IV, composite score) stay absent, so the panel
    shows '—' rather than a fabricated value."""
    t = trade or {}
    delta = _num(t.get("short_delta"))
    entry_vega = _num(t.get("entry_vega"))
    # PoP ≈ 1 − |short-leg delta| (standard quick estimate). Skip the stored 0
    # default (a signal that lacked delta) so we never show a false 100%.
    pop = round((1.0 - abs(delta)) * 100, 1) if delta else None
    return {
        "symbol": t.get("symbol", ""),
        "type": t.get("strategy", ""),
        "trade_type": t.get("trade_type", ""),
        "credit": _num(t.get("entry_credit")),
        "max_loss": _max_loss_per_share(t),
        "expiration": t.get("expiration", ""),
        "short_strike": t.get("short_strike"),
        "long_strike": t.get("long_strike"),
        "call_short": t.get("call_short"),
        "call_long": t.get("call_long"),
        # A DEBIT trade (LONG_CALL/LONG_PUT/BULL_CALL/BEAR_PUT) stores
        # short_strike/long_strike/width as None and its real strikes ONLY here
        # (the ledger's debit-trade writer in ``options-scanner``), in the
        # canonical {kind, side, strike, qty} shape that detail.contract_lines
        # prefers. Dropping it left contract_lines nothing
        # to fall back to, so the contract card vanished entirely for exactly the
        # trades whose strikes live nowhere else. None for a credit spread, which
        # keeps taking the strike-key path.
        "legs": t.get("legs"),
        "width": _num(t.get("width")),
        # NOT coerced. An iron condor stores BOTH breakevens as the string
        # "put_be/call_be" (scanner_engine.py:1069), and ``_num`` is a bare
        # float() -- which raises on the slash and returns None, destroying the
        # value before ``detail.breakeven_text`` (which parses exactly that
        # shape) could see it. Passed through as stored so the slash-aware
        # formatter decides; it handles a plain float, a numeric string and an
        # unparseable one (-> em-dash) alike, so nothing downstream needs a float.
        "breakeven": t.get("breakeven"),
        "dte": _dte_from_expiration(t.get("expiration")),
        "short_delta": delta,
        "net_theta": _num(t.get("net_theta")),
        "net_vega": (-entry_vega) if entry_vega is not None else None,
        "underlying_price": _num(t.get("underlying_at_entry")),
        "pop_pct": pop,
        "id": t.get("trade_id"),
        # A trade idea's own id, so the panel's Send Live Order opens the ticket
        # that reads the idea from the Ledger (the panel's offer). None for
        # every other row, whose legs travel as a spec instead.
        "live_idea": t.get("trade_id") if is_idea(t) else None,
    }


def close_prompt_label(trade) -> str:
    """The Close dialog's input label for one ledger row.

    ⚠ **The two directions close in opposite directions.** A credit spread pays a
    DEBIT to close; a long option or debit vertical RECEIVES a credit — so asking
    a long call for its "Exit debit" named the wrong side of the trade, on top of
    an engine that then booked the P/L with the credit formula.

    Both spell out "per spread", because the ledger stores per-SHARE prices: a
    200 typed where 2.00 belongs books a 100x result that nothing downstream
    flags. An absent ``direction`` reads as a credit spread, which is what every
    pre-D3 row is.
    """
    row = trade if isinstance(trade, dict) else {}
    if str(row.get("direction") or "").upper() == "DEBIT":
        return "Exit credit received (per spread)"
    return "Exit debit paid (per spread)"


def merge_detail(base, detail):
    """Overlay non-None live-analyze ``detail`` fields onto a synth signal dict.

    Returns a NEW dict (base is not mutated); a None field in ``detail`` never
    clobbers the stored value, so missing live data keeps the entry-time view."""
    out = dict(base or {})
    for k, v in (detail or {}).items():
        if v is not None:
            out[k] = v
    return out


def _dress_ledger_table(table):
    """The cell slots every ledger frame's table wears (all three are the same
    table, holding different rows)."""
    # Symbol cell gets a colored left-border + faint tint when the row is
    # at-risk (rescue_state tested/critical). Plain cell otherwise.
    # An idea or condor row also wears its tag (a fixed class: ``tag_of``).
    table.add_slot('body-cell-symbol', r'''
      <q-td :props="props">
        <span v-if="props.row._rescue_class" :class="props.row._rescue_class + ' pl-1.5'">
          {{ props.value }}
        </span>
        <span v-else>{{ props.value }}</span>
        <q-badge v-if="props.row.tag" class="ml-2" :label="props.row.tag"
                 :class="props.row._tag_class"/>
      </q-td>
    ''')
    # Credit / Risk show 2 decimals (numeric value kept for sorting).
    for _f in ("entry_credit_total", "max_loss_total"):
        table.add_slot(f'body-cell-{_f}', r'''
          <q-td :props="props" class="text-right">
            {{ props.value == null ? '—' : Number(props.value).toFixed(2) }}
          </q-td>
        ''')
    # P/L: 2 decimals, signed, green/red/grey (class from _pnl_class).
    table.add_slot('body-cell-pnl', r'''
      <q-td :props="props" class="text-right">
        <span v-if="props.value == null">—</span>
        <span v-else :class="props.row._pnl_class + ' font-semibold'">
          {{ (props.value >= 0 ? '+' : '') + Number(props.value).toFixed(2) }}
        </span>
      </q-td>
    ''')
    # Status as a Deep Slate pill (OPEN blue-accent / closed grey).
    table.add_slot('body-cell-status', r'''
      <q-td :props="props">
        <q-badge :class="props.row._status_class" :label="props.value"/>
      </q-td>
    ''')


def render():
    """Paper Ledger: the header line, the ledger and the shared detail panel,
    whose footer carries the selected trade's actions (bus-fed)."""
    raw_by_id: dict = {}
    # sel_id: the clicked trade; live: {trade_id: live-analyze detail};
    # analyze_popup_for: the trade whose Analyze BUTTON result pops the dialog;
    # close_field: the exit-price field of the open Close dialog.
    # trades: the last ledger read, so a live-mark repaint needs no fetch.
    # marks: the live P/L per open trade (``live_marks``), overlaid on ``trades``.
    state = {"sel_id": None, "live": {}, "analyze_popup_for": None,
             "close_field": None, "trades": [], "marks": {}}
    # The WEBSITE's build (live.neuralstrike.co) is read-only: none of this
    # page's commands (Refresh, Close, Delete, Analyze, and the
    # live analysis a row click asks for), and no Expected Move hand-off (a stash every visitor
    # of the process would share). Gated on the PROCESS.
    _may_enqueue = _shell.may_enqueue()
    refresh_btn = analyze_btn = None

    with kit.page():
        head = kit.header(screen_names.name("/options/paper"), view="options:paper_trades")
        if _may_enqueue:
            with head.actions:
                kit.button("Delete all closed", kind="danger",
                           icon="delete_sweep",
                           on_click=lambda: delete_closed_dlg.open())
                refresh_btn = kit.button("Refresh", kind="secondary",
                                         icon="refresh", on_click=lambda: _reload())
        status = kit.status_line()
        with ui.row().classes("w-full no-wrap gap-4 items-start"):
            ledger = kit.region("Refreshing the ledger…", classes="flex-grow min-w-0")
            with ledger.content:
                # One frame per book: the operator's own trades, then the trade
                # ideas, then the shadow ideas (``FRAMES``). No selection
                # checkbox — clicking a row in any of them selects it, which
                # drives the one detail panel and the action footer inside it.
                frames, tables = {}, {}
                for key, title in FRAMES:
                    frames[key] = ui.column().classes(f"{CARD} w-full min-w-0 gap-2")
                    with frames[key]:
                        kit.section_title(title)
                        tables[key] = kit.table(paper_columns(), numeric=_NUMERIC,
                                                decimals=exit_columns.DECIMALS)
                kit.tour_mark(frames[FRAME_TRADES], "paper-trades")
                kit.tour_mark(frames[FRAME_IDEAS], "paper-ideas")
                kit.tour_mark(frames[FRAME_SHADOW], "paper-shadow")
                # The P/L by account, under the rows it sums.
                summary_box = kit.tour_mark(ui.column().classes(
                    f"{CARD} w-full min-w-0 gap-1"), "paper-summary")
                with summary_box:
                    kit.section_title("P/L by account")
                    summary_table = kit.table(summary_columns(),
                                              numeric=_SUMMARY_NUMERIC)
                    summary_note = ui.label("").classes(f"text-xs {MUTED}")
            detail_panel = detail.render()
            # The handle is not an element; its column is the actions row's parent.
            kit.tour_mark(detail_panel.actions.parent_slot.parent, "paper-detail")

    for table in tables.values():
        _dress_ledger_table(table)
    # Summary P/L cells: signed, 2 decimals, green/red/grey like the ledger's.
    for _f in _SUMMARY_PNL:
        summary_table.add_slot(f'body-cell-{_f}', r'''
          <q-td :props="props" class="text-right">
            <span v-if="props.value == null">—</span>
            <span v-else :class="props.row._''' + _f + r'''_class + ' font-semibold'">
              {{ (props.value >= 0 ? '+' : '') + Number(props.value).toFixed(2) }}
            </span>
          </q-td>
        ''')
    summary_table.add_slot('body-cell-win_rate', r'''
      <q-td :props="props" class="text-right">
        {{ props.value == null ? '—' : Number(props.value).toFixed(2) + '%' }}
      </q-td>
    ''')

    # The selected trade's actions: danger leftmost, primary rightmost. Built
    # ONCE - the footer shows only while a row is shown, so nothing here can be
    # pressed with no selection and no button prints "click a row first".
    if _may_enqueue:
        with detail_panel.actions:
            kit.button("Delete", kind="danger", icon="delete",
                       on_click=lambda: _delete()).classes("mr-auto")
            kit.button("Expected Move", kind="secondary", icon="show_chart",
                       on_click=lambda: _send_em())
            analyze_btn = kit.button("Analyze", kind="secondary", icon="biotech",
                                     on_click=lambda: _analyze())
            # "Close trade", not "Close": a dialog's own Close dismisses it.
            kit.button("Close trade", kind="primary", icon="check_circle",
                       on_click=lambda: _close())

    # Built once at the page's own level and retitled per use: a dialog built
    # inside a repainted container dies with its slot. The website builds none:
    # nothing there can open one.
    close_dlg = delete_dlg = delete_closed_dlg = analyze_dlg = None
    if _may_enqueue:
        close_dlg = kit.confirm("Close trade", confirm_text="Close trade",
                                on_confirm=lambda: _confirm_close())
        delete_dlg = kit.confirm("Delete this trade?", DELETE_BODY,
                                 confirm_text="Delete", danger=True,
                                 on_confirm=lambda: _confirm_delete())
        delete_closed_dlg = kit.confirm(
            "Delete every closed trade?",
            DELETE_CLOSED_BODY,
            confirm_text="Delete all closed", danger=True,
            on_confirm=lambda: _confirm_delete_closed())
        analyze_dlg = kit.info_dialog("Trade analysis",
                                      width="min-w-[360px] max-w-[460px]")

    # Last-seen bus cache versions for the fetch-free repaint/notify timers.
    seen = {"trades": None, "analyze": None, "live": None}

    def _render_detail(trade):
        """Paint the detail panel for ``trade``: stored synth view + any cached
        live-analyze overlay for that trade."""
        if not trade:
            detail_panel.clear()
            return
        base = synth_from_trade(trade)
        live = state["live"].get(trade.get("trade_id"))
        detail_panel.update(merge_detail(base, live))

    @guard
    def _request_analyze(trade_id, symbol=""):
        if not _may_enqueue:
            return
        # No status line: the panel repaints when the result lands.
        bus_client.request("options",
                           {"type": "paper_analyze", "args": {"trade_id": trade_id}})

    def _populate(pt):
        """Paint the ledger table from the cached paper-trades view."""
        ledger.busy.hide()
        if refresh_btn is not None:
            kit.set_busy(refresh_btn, False)
        pt = pt or {}
        state["trades"] = on_ledger(pt.get("trades"))
        _paint()

    sent = {}

    def _moved(key, rows):
        """Whether ``rows`` differ from what was last sent under ``key``; keeps a
        COPY, because the row dicts are rebuilt and stamped in place."""
        copy = [dict(r) for r in rows]
        if sent.get(key) == copy:
            return False
        sent[key] = copy
        return True

    def _paint(live_only=False):
        """Paint the rows held in ``state["trades"]`` with the live marks over
        them. ``live_only`` (a live-mark repaint) leaves the detail panel as it
        is: rebuilding it every few seconds would close whatever is open in it."""
        trades = apply_live(state["trades"], state["marks"])
        raw_by_id.clear()
        for t in trades:
            if t.get("trade_id"):
                raw_by_id[t["trade_id"]] = t
        groups = frame_rows(paper_rows(trades))
        shown = shown_frames(groups)
        for key, table in tables.items():
            rows = kit.mark_selected(groups[key], state.get("sel_id"))
            # Sent only when it moved (audit IO-04): the live marks repaint every
            # few seconds, mostly to the same figures. The setter sends it.
            if _moved(("table", key), rows):
                table.rows = rows
            frames[key].set_visibility(key in shown)
        # Keep the open detail panel in sync with the freshly-cached trades
        # (preserving any live-analyze overlay for the selected trade).
        sel = None if live_only else state.get("sel_id")
        if sel and sel in raw_by_id:
            _render_detail(raw_by_id[sel])
        elif sel:
            detail_panel.clear()  # selected trade no longer present
        text = ledger_status(trades, live=bool(state["marks"]))
        if status.text != text:
            status.text = text
        summary = pnl_summary(trades)
        if _moved("summary", summary):
            summary_table.rows = summary
        note = pnl_summary_note(summary)
        if summary_note.text != note:
            summary_note.text = note
        summary_note.set_visibility(bool(summary_note.text))
        summary_box.set_visibility(bool(summary))

    def _select(event):
        row = event.args[1] if isinstance(event.args, list) and len(event.args) > 1 else event.args
        t = raw_by_id.get(row.get("id")) if isinstance(row, dict) else None
        if t:
            state["sel_id"] = t.get("trade_id")
            # Every frame: the accent leaves a row in another frame too.
            for key, table in tables.items():
                kit.mark_selected(table.rows, state["sel_id"])
                table.update()
                sent[("table", key)] = [dict(r) for r in table.rows]
            _render_detail(t)                     # instant stored-data view
            _request_analyze(t.get("trade_id"), t.get("symbol", ""))  # live overlay

    for table in tables.values():
        table.on("rowClick", _select)

    def _selected_trade():
        """The clicked trade, or None. Silent: the action footer is only visible
        while a row is shown, so 'click a row first' is unreachable."""
        return raw_by_id.get(state.get("sel_id"))

    def _send_em():
        t = _selected_trade()
        if t:
            handoff.send_to_expected_move(
                handoff.signal_to_em_payload(synth_from_trade(t)))

    @guard
    def _reload():
        if not _may_enqueue:
            return
        bus_client.request("options", {"type": "paper_reload"})
        ledger.busy.show("Refreshing the ledger…")
        kit.set_busy(refresh_btn)

    @guard
    def _close():
        t = _selected_trade()
        if not t:
            return
        close_dlg.title.text = f"Close {t.get('symbol', '')} {t.get('strategy', '')}"
        close_dlg.content.clear()
        with close_dlg.content:
            state["close_field"] = kit.number_field(
                close_prompt_label(t), value=0.0, min=0, format="%.2f", width="w-40")
        close_dlg.open()

    def _confirm_close():
        if not _may_enqueue:
            return
        t, field = _selected_trade(), state["close_field"]
        if not t or field is None or not field.validate():
            return False
        bus_client.request("options", {
            "type": "paper_close",
            "args": {"trade_id": t.get("trade_id"), "debit": float(field.value)},
        })
        kit.toast("info", f"Closing {t.get('symbol', '')} — the ledger updates "
                          "when the engine confirms.")

    @guard
    def _delete():
        t = _selected_trade()
        if not t:
            return
        delete_dlg.title.text = f"Delete the {t.get('symbol', '')} {t.get('strategy', '')}?"
        delete_dlg.body.text = delete_body(t)
        delete_dlg.open()

    def _confirm_delete():
        if not _may_enqueue:
            return
        t = _selected_trade()
        if not t:
            return
        bus_client.request("options", {"type": "paper_delete",
                                       "args": {"trade_id": t.get("trade_id")}})
        kit.toast("info", f"Deleting {t.get('symbol', '')} — the row clears when "
                          "the engine confirms.")

    def _confirm_delete_closed():
        if not _may_enqueue:
            return
        bus_client.request("options", {"type": "paper_delete_closed"})
        kit.toast("info", "Deleting every closed trade — the ledger updates when "
                          "the engine confirms.")

    def _show_analyze_popup(res):
        """Fill the page's information dialog with the Analyze verdict (verdict +
        rationale + metrics), rather than building one dialog per result."""
        res = res or {}
        action = res.get("action", "—")
        analyze_dlg.title.text = f"{res.get('symbol', '')} · Trade analysis"
        analyze_dlg.content.clear()
        with analyze_dlg.content:
            ui.label(action).classes(
                f"text-weight-bold px-2 py-1 rounded-[6px] {verdict_class(action)} "
                "text-[#111] w-fit")
            if res.get("rationale"):
                ui.label(res["rationale"]).classes("text-sm")
            if res.get("note"):
                ui.label(res["note"]).classes(f"text-sm {MUTED}")
            rows = analyze_popup_rows(res)
            if rows:
                with ui.column().classes("w-full gap-1 pt-2"):
                    for label, text, color in rows:
                        with ui.row().classes("justify-between w-full no-wrap"):
                            ui.label(label).classes(f"text-sm {MUTED}")
                            ui.label(text).classes(
                                f"text-sm text-weight-medium text-[{color}]")
        analyze_dlg.open()

    @guard
    def _analyze():
        if not _may_enqueue:
            return
        t = _selected_trade()
        if not t:
            return
        # Mark this trade so its analyze RESULT pops the descriptive dialog (row
        # clicks analyze too, but only update the panel — no popup).
        state["analyze_popup_for"] = t.get("trade_id")
        bus_client.request("options",
                           {"type": "paper_analyze", "args": {"trade_id": t.get("trade_id")}})
        kit.set_busy(analyze_btn)

    # Initial paint from the bus cache (graceful-empty if the service is cold).
    seen["trades"] = bus_client.read_version("options:paper_trades")
    seen["analyze"] = bus_client.read_version("options:paper_analyze")
    seen["live"] = bus_client.read_version(LIVE_VIEW)
    state["marks"] = live_marks(bus_client.read(LIVE_VIEW))
    _populate(bus_client.read("options:paper_trades") or {})

    @guard_async
    async def _maybe_repaint():
        # Fetch-free: only re-read + repaint the ledger when its version changes
        # (the service bumps it after reload/close/delete/delete-all). The live
        # marks repaint the rows already held, with no Ledger read. Also watch
        # the analyze view and surface its result via notify when it lands.
        # ONE batched probe, and every read, off the event loop (audit IO-04).
        # The live analysis answers the owner's own clicks: never read on the
        # website, which asks for none.
        watched = ("options:paper_trades", LIVE_VIEW) + (
            ("options:paper_analyze",) if _may_enqueue else ())
        vers = await run.io_bound(bus_client.read_versions, watched)
        version, lv = vers.get("options:paper_trades"), vers.get(LIVE_VIEW)
        live_moved = lv != seen["live"]
        if live_moved:
            seen["live"] = lv
            state["marks"] = live_marks(await run.io_bound(bus_client.read, LIVE_VIEW))
        if version != seen["trades"]:
            seen["trades"] = version
            _populate(await run.io_bound(bus_client.read, "options:paper_trades") or {})
        elif live_moved:
            _paint(live_only=True)

        av = vers.get("options:paper_analyze")
        if _may_enqueue and av != seen["analyze"]:
            seen["analyze"] = av
            res = await run.io_bound(bus_client.read, "options:paper_analyze") or {}
            tid, det = res.get("trade_id"), res.get("detail")
            if tid and det:
                state["live"][tid] = det              # cache the live overlay
            # Re-render with the live overlay if it's for the selected trade.
            if tid and tid == state.get("sel_id") and tid in raw_by_id:
                _render_detail(raw_by_id[tid])
            # If this result was triggered by the Analyze BUTTON, pop the
            # descriptive dialog (verdict + rationale + metrics). Row-click
            # analyses update the detail panel silently (no popup).
            if tid and tid == state.get("analyze_popup_for"):
                state["analyze_popup_for"] = None
                kit.set_busy(analyze_btn, False)
                _show_analyze_popup(res)

    ui.timer(2.0, _maybe_repaint)
