"""EOD Report — pure builders + thin render().

Reads the already-published Redis caches (``options:*``) and
builds a Summary and a Detailed end-of-day report as an HTML *fragment* + a
shared CSS string (one source of truth for both the in-app view and the exported
standalone ``.html`` files). Mirrors the ``gamma.py`` Explain pattern: NiceGUI's
``ui.html`` strips ``<style>``, so the CSS goes through ``ui.add_css`` in-app and
is inlined into the document on export.

The webgui reads Redis only — no app-engine imports — so this page honors the
3-tier rule (webgui imports only ``nicegui`` + ``shared.bus`` + ``shared.contracts``).
Every builder is defensive: a missing/empty cache renders a "No data" note rather
than raising.
"""
from __future__ import annotations

import screen_names
import datetime as dt
import os
import re
import tempfile
from html import escape
from pathlib import Path
from zoneinfo import ZoneInfo

import bus_client
from nicegui import run, ui

from pages import ui_kit as kit
from pages.fmt import float_or  # the ONE copy (pages/fmt.py)
from pages.options import theme
from pages.ui_guard import guard, guard_async

def _num(v, default=None):
    return float_or(v, default)


# Where generated standalone reports are archived (under the gitignored data dir).
ARCHIVE_ROOT = Path(__file__).resolve().parents[1] / "data" / "eod"

_CT = ZoneInfo("America/Chicago")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# The system stack used when [typography].family is empty (= keep the app
# default). Named rather than inlined so the fallback is one thing, not two.
_SYSTEM_FONT = "-apple-system, system-ui, Roboto, sans-serif"


def build_eod_css(theme_values) -> str:
    """The report's stylesheet, in the app's own colours. PURE.

    ⚠ TWO destinations, and that is why this stays raw CSS instead of becoming
    kit tokens: ``ui.add_css`` in both frames (this page's one documented
    escape hatch) and :func:`wrap_document` into the standalone
    ``summary.html`` / ``detail.html`` that ``/eod/file`` serves — RAW
    documents, with no NiceGUI, no Tailwind and no app stylesheet behind them.
    The design says those "take the navy background, IBM Plex and the button
    look in their own inline CSS", so this is RECOLOURED, not deleted and not
    routed through the kit.

    Every colour comes from ``theme`` — which is also what makes the exported
    document follow Settings → Appearance. What was here instead: Segoe UI, a
    ``#e8e8e8`` text tier, six ``opacity:`` dims, four
    ``rgba(255,255,255,…)`` hairlines and washes, a ``#64b5f6`` link, and
    ``.pos``/``.neg`` at ``#4caf50``/``#ef5350`` — a FOURTH green/red pair
    beside the three the design already counted. ``_pn_class`` returns ``""``
    for zero, which already matches "muted for zero", and is untouched.

    ⚠ Every rule must keep its ``.eod-report`` prefix: this is injected
    APP-WIDE by ``ui.add_css``, so an unscoped rule would restyle every other
    page in the app.

    ⚠ The tile's colour sits on ``.tile``, NOT on ``.tile .v`` — a specificity
    trap that a first draft walked straight into and a screenshot did not show.
    ``.eod-report .tile .v`` is THREE classes and out-specifies
    ``.eod-report .neg``, which is two, so the two P/L tiles rendered title
    white while still reading as red to the eye; measured,
    ``getComputedStyle(".v.neg").color`` was ``rgb(238,241,246)``. On ``.tile``
    an unsigned value INHERITS the title colour while a signed one is claimed
    by the directly-matching ``.pos`` / ``.neg`` rule, since a rule that
    matches an element always beats one it merely inherits.
    """
    p = theme_values["palette"]
    s = theme_values["semantic"]
    font = (theme_values["typography"].get("family") or "").strip() or _SYSTEM_FONT
    return f"""
.eod-report {{ font-family: {font}; color: {p['text']}; }}
.eod-report h1 {{ font-size: 1.4rem; margin: 0 0 .25rem; color: {p['title']}; }}
.eod-report h2 {{ font-size: 1.05rem; margin: 1.2rem 0 .4rem; color: {p['title']};
                 border-bottom: 1px solid {p['card_border']}; padding-bottom: .2rem; }}
.eod-report h3, .eod-report h4 {{ color: {p['title']}; }}
.eod-report .meta {{ color: {p['muted']}; font-size: .8rem; margin-bottom: .6rem; }}
.eod-report table {{ border-collapse: collapse; width: 100%; font-size: .82rem; margin: .3rem 0; }}
.eod-report th, .eod-report td {{ text-align: left; padding: 4px 8px;
                 border-bottom: 1px solid {p['card_border']}; }}
.eod-report th {{ color: {p['icon']}; font-weight: 600; }}
.eod-report .tiles {{ display: flex; flex-wrap: wrap; gap: .6rem; margin: .4rem 0; }}
.eod-report .tile {{ background: {p['card_bg']}; border: 1px solid {p['card_border']};
                 border-radius: 12px; padding: .5rem .8rem; min-width: 120px;
                 color: {p['title']}; }}
.eod-report .tile .k {{ font-size: .72rem; color: {p['icon']}; }}
.eod-report .tile .v {{ font-size: 1.1rem; font-weight: 700; }}
.eod-report .pos {{ color: {s['positive']}; }}
.eod-report .neg {{ color: {s['negative']}; }}
.eod-report .none {{ color: {p['muted']}; font-style: italic; }}
.eod-report .summary-line {{ margin: .3rem 0; }}
.eod-report a {{ color: {p['primary']}; }}
.eod-report .eod-toc {{ margin: .4rem 0 .8rem; font-size: .85rem; color: {p['muted']}; }}
.eod-report .eod-toc a {{ margin-right: .2rem; }}
.eod-report details.eod-sec {{ margin: .5rem 0; border: 1px solid {p['card_border']};
    border-radius: 12px; padding: .2rem .7rem; background: {p['card_bg']}; }}
.eod-report details.eod-sec > summary {{ cursor: pointer; font-size: 1.0rem;
    font-weight: 600; padding: .35rem 0; color: {p['title']}; }}
.eod-report details.eod-sec[open] > summary {{ border-bottom: 1px solid {p['card_border']};
    margin-bottom: .3rem; }}
.eod-report .book-now {{ color: {p['muted']}; font-size: .82rem; margin: .25rem 0 .4rem; }}
.eod-report .book-note {{ color: {p['muted']}; font-size: .78rem; margin: .25rem 0 .1rem; }}
"""


# Scoped to .eod-report so the in-app add_css does not leak into the rest of the
# app. Resolved once at import, like every other theme-derived constant: the
# theme itself is read once at webgui startup.
EOD_CSS = build_eod_css(theme.THEME)

# The exported document's ground — the same three-stop radial ``build_surface_css``
# paints on ``<body>`` for every page. A body background is propagated to the
# canvas when ``<html>`` has none, so a short report still fills the window.
_P = theme.THEME["palette"]
DOC_BODY_BG = (f"radial-gradient(130% 90% at 50% -20%,{_P['page_bg1']} 0%,"
               f"{_P['page_bg2']} 55%,{_P['page_bg3']} 100%) fixed")


# ----------------------------------------------------------------------------- #
# Document wrapper + formatting helpers
# ----------------------------------------------------------------------------- #
def wrap_document(fragment: str, css: str, title: str) -> str:
    """Wrap a report fragment + CSS into a standalone HTML document for export.

    ⚠ It carries the app's web-font ``<link>`` as well as the CSS. This document
    is served by ``/eod/file`` with no app stylesheet behind it, so without the
    link the ``font-family`` would name a face the document never loads and fall
    back to the same system stack it used to hard-code — "IBM Plex" would be a
    claim the file does not keep. The cost is that the font (and only the font)
    comes off the network: opened with no connection, the document still renders
    in the stack's own fallback. ``theme.FONT_HEAD_HTML`` is ``""`` when no web
    font is configured, so this follows the config rather than pinning a URL.
    """
    return (
        "<!DOCTYPE html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        f"<title>{escape(title)}</title>{theme.FONT_HEAD_HTML}"
        f"<style>{css}</style></head>"
        f"<body style=\"background:{DOC_BODY_BG};margin:0;padding:1.2rem\">"
        f"{fragment}</body></html>"
    )


def _money(v) -> str:
    from pages import fmt                         # the one money formatter (audit UI-08)
    return fmt.money(v)


def _cell(v) -> str:
    return f"<td>{escape('' if v is None else str(v))}</td>"


def _pn_class(v) -> str:
    """CSS class for a signed number ('pos'/'neg'/'')."""
    n = _num(v)
    return "" if n is None or n == 0 else ("pos" if n > 0 else "neg")


def _table(headers, rows_html, empty="No data") -> str:
    if not rows_html:
        return f'<p class="none">{escape(empty)}</p>'
    head = "".join(f"<th>{escape(h)}</th>" for h in headers)
    body = "".join(rows_html)
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


# ----------------------------------------------------------------------------- #
# Per-section builders (each returns a fragment; tolerates None / empty caches)
# ----------------------------------------------------------------------------- #
def captured_section(cache) -> str:
    sigs = cache.get("signals", []) if isinstance(cache, dict) else []
    rows = []
    for s in sigs:
        drift = _num(s.get("score_drift"))
        drift_txt = f"{drift:.2f}" if drift is not None else "—"
        rows.append(
            "<tr>"
            + _cell(s.get("symbol"))
            + _cell(s.get("score"))
            + _cell(s.get("current_score"))
            + f'<td class="{_pn_class(drift)}">{drift_txt}</td>'
            + _cell(s.get("recommendation"))
            + f'<td class="{_pn_class(s.get("unrealized_pnl"))}">{_money(s.get("unrealized_pnl"))}</td>'
            + "</tr>"
        )
    return _table(
        ["Symbol", "Entry score", "Current", "Drift", "Action", "Open P/L"],
        rows, empty="No captured signals.")


# "Entry", matching the Paper Ledger and Captured Signals: this book holds
# debits too, and a debit is stored as a negative credit.
_CLOSED_COLS = ["Symbol", "Strategy", "Entry", "Exit", "Realized", "Reason",
                "Time (CT)"]


def _closed_time(ts) -> str:
    """HH:MM from an ISO ``close_ts`` (written in CT by close_signal_manually)."""
    s = str(ts or "")
    return s[11:16] if len(s) >= 16 else "—"


def _dec2(v) -> str:
    n = _num(v)
    return f"{n:.2f}" if n is not None else "—"


def captured_closed_rows(cache) -> list:
    """Row HTML strings for today's closed captured outcomes."""
    closed = cache.get("closed", []) if isinstance(cache, dict) else []
    rows = []
    for c in closed:
        rows.append(
            "<tr>"
            + _cell(c.get("symbol"))
            + _cell(c.get("strategy"))
            + _cell(_dec2(c.get("entry_credit")))
            + _cell(_dec2(c.get("exit_value")))
            + f'<td class="{_pn_class(c.get("realized_pnl"))}">{_money(c.get("realized_pnl"))}</td>'
            + _cell(c.get("exit_reason"))
            + _cell(_closed_time(c.get("close_ts")))
            + "</tr>"
        )
    return rows


def captured_closed_section(cache) -> str:
    """A table of today's auto/manually closed captured trades + a day realized total.

    Graceful-empty ("No captured trades closed today."). Reads
    ``cache:options:captured_closed`` = ``{"closed": [...], "total_realized": …}``."""
    cache = cache if isinstance(cache, dict) else {}
    table = _table(_CLOSED_COLS, captured_closed_rows(cache),
                   empty="No captured trades closed today.")
    total = cache.get("total_realized")
    total_line = (
        '<p class="summary-line">Day realized: '
        f'<span class="{_pn_class(total)}">{_money(total)}</span></p>'
    )
    return table + total_line


def paper_section(trades_cache, account_cache) -> str:
    account_cache = account_cache if isinstance(account_cache, dict) else {}
    snap = account_cache.get("snapshot") if account_cache.get("has_account") else None
    if isinstance(snap, dict):
        summary = (
            '<p class="summary-line">'
            f'Equity {_money(snap.get("equity"))} · '
            f'Session P/L <span class="{_pn_class(snap.get("session_pnl"))}">'
            f'{_money(snap.get("session_pnl"))}</span> · '
            f'Realized {_money(snap.get("realized_pnl"))} · '
            f'Open unrealized <span class="{_pn_class(snap.get("open_unrealized"))}">'
            f'{_money(snap.get("open_unrealized"))}</span> · '
            f'{int(_num(snap.get("open_count"), 0))} open'
            "</p>"
        )
    else:
        summary = '<p class="none">No paper account.</p>'

    trades = trades_cache.get("trades", []) if isinstance(trades_cache, dict) else []
    rows = []
    # The user's own rows: the posted trade ideas have their own section.
    for t in split_ledger(trades)[0]:
        rows.append(
            "<tr>"
            + _cell(t.get("symbol"))
            + _cell(t.get("strategy"))
            + _cell(t.get("status"))
            + _cell((t.get("entry_time") or "")[:19])
            + f'<td class="{_pn_class(t.get("realized_pnl"))}">{_money(t.get("realized_pnl"))}</td>'
            + "</tr>"
        )
    table = _table(
        ["Symbol", "Strategy", "Status", "Entry", "Realized P/L"], rows,
        empty="No paper trades.")
    return summary + table


def scanner_section(scan_cache) -> str:
    scan_cache = scan_cache if isinstance(scan_cache, dict) else {}

    def _signal_table(sigs):
        rows = []
        for s in (sigs or []):
            rows.append("<tr>" + _cell(s.get("symbol"))
                        + _cell(s.get("composite_score")) + "</tr>")
        return _table(["Symbol", "Score"], rows, empty="No signals.")

    return (
        "<h2>0-DTE</h2>" + _signal_table(scan_cache.get("signals_0dte"))
        + "<h2>Swing</h2>" + _signal_table(scan_cache.get("signals_swing"))
    )


# ----------------------------------------------------------------------------- #
# Trade normalization + period/breakdown aggregation (additive)
# ----------------------------------------------------------------------------- #
def _ct_naive(ts):
    """A naive Central datetime from an ISO string or a datetime, or None.

    A stamp that carries a UTC offset is converted to America/Chicago first; a
    naive one is already Central by the repo's rule and is left alone."""
    if isinstance(ts, dt.datetime):
        d = ts
    else:
        try:
            d = dt.datetime.fromisoformat(str(ts or "").strip())
        except ValueError:
            return None
    if d.tzinfo is not None:
        d = d.astimezone(_CT).replace(tzinfo=None)
    return d


def _date_of(ts):
    """YYYY-MM-DD (Central) from an ISO timestamp string, or None."""
    s = str(ts or "")
    if not (len(s) >= 10 and s[4] == "-" and s[7] == "-"):
        return None
    if len(s) > 19:   # may carry an offset: take the Central date, not the written one
        d = _ct_naive(s)
        if d is not None:
            return d.date().isoformat()
    return s[:10]


def normalize_trades(raw, *, kind):
    """Map a book's raw trade dicts into one uniform shape:
    {symbol, strategy, trade_type, status, entry_date, exit_date, realized_pnl}.
    ``kind`` = 'ledger' (manual paper_trades) | 'captured' (scanner signals
    tracked to a close).

    No entry credit is carried: summed over a period it netted credits received
    against debits paid (a debit is stored as a negative credit), so a book of
    debit trade ideas showed a large negative "credit collected" that read as a
    loss. Realized P/L is the performance figure."""
    out = []
    for t in raw or []:
        t = t or {}
        if kind == "captured":
            # A captured row carries the signal's OWN timestamp names, so this
            # branch only points ``_date_of`` at them - the same job it does for
            # the ledger, not a second date parser.
            entry, exit_ = "first_seen_ts", "close_ts"
        else:
            entry, exit_ = "entry_time", "exit_time"
        out.append({
            "symbol": t.get("symbol"),
            "strategy": t.get("strategy"),
            "trade_type": t.get("trade_type"),
            "status": t.get("status"),
            "entry_date": _date_of(t.get(entry)),
            "exit_date": _date_of(t.get(exit_)),
            "realized_pnl": _num(t.get("realized_pnl")),
        })
    return out


def _period_ranges(today):
    """(start_date, end_date) inclusive for daily / weekly(WTD) / mtd / ytd."""
    return {
        "daily": (today, today),
        "weekly": (today - dt.timedelta(days=today.weekday()), today),  # Monday→today
        "mtd": (today.replace(day=1), today),
        "ytd": (today.replace(month=1, day=1), today),
    }


def _parse_date(s):
    try:
        return dt.date.fromisoformat(str(s)[:10])
    except (TypeError, ValueError):
        return None


def _in_range(date_str, lo, hi):
    d = _parse_date(date_str)
    return d is not None and lo <= d <= hi


def period_buckets(norm_trades, today):
    """{daily, weekly, mtd, ytd} each {realized, closed, wins, losses, win_rate, opened}.
    Realized/closed bucket by EXIT date; opened by ENTRY date."""
    out = {}
    for name, (lo, hi) in _period_ranges(today).items():
        realized = wins = losses = closed = opened = 0.0
        for t in norm_trades or []:
            if _in_range(t.get("exit_date"), lo, hi):
                closed += 1
                pnl = _num(t.get("realized_pnl"))
                if pnl is not None:
                    realized += pnl
                    if pnl > 0:
                        wins += 1
                    elif pnl < 0:
                        losses += 1
            if _in_range(t.get("entry_date"), lo, hi):
                opened += 1
        decided = wins + losses
        out[name] = {
            "realized": round(realized, 2), "closed": int(closed),
            "wins": int(wins), "losses": int(losses),
            "win_rate": (wins / decided) if decided else None,
            "opened": int(opened),
        }
    return out


def breakdown_rows(norm_trades, key):
    """Group normalized trades by ``key`` ('strategy'|'trade_type'|'status').
    Each row: {group, trades, open, closed, realized, wins, losses, win_rate}.
    Sorted by trade count desc. A missing/None key value groups under '—'."""
    groups = {}
    for t in norm_trades or []:
        g = t.get(key) or "—"
        b = groups.setdefault(g, {"group": g, "trades": 0, "open": 0, "closed": 0,
                                  "realized": 0.0, "wins": 0, "losses": 0})
        b["trades"] += 1
        st = (t.get("status") or "").upper()
        if st == "OPEN":
            b["open"] += 1
        else:
            b["closed"] += 1
        pnl = _num(t.get("realized_pnl"))
        if pnl is not None:
            b["realized"] += pnl
            if pnl > 0:
                b["wins"] += 1
            elif pnl < 0:
                b["losses"] += 1
    rows = []
    for b in groups.values():
        decided = b["wins"] + b["losses"]
        b["realized"] = round(b["realized"], 2)
        b["win_rate"] = (b["wins"] / decided) if decided else None
        rows.append(b)
    return sorted(rows, key=lambda r: r["trades"], reverse=True)


def _pct(frac):
    n = _num(frac)
    return "—" if n is None else f"{n * 100:.2f}%"


def toc(sections):
    """An anchor-link table of contents: sections = [(id, title), ...]."""
    links = " · ".join(f'<a href="#{escape(i)}">{escape(t)}</a>' for i, t in sections)
    return f'<nav class="eod-toc">{links}</nav>'


def details_section(anchor, title, body, *, open=True):
    """A collapsible section (native <details>, no JS — works in-app + exported)."""
    op = " open" if open else ""
    return (f'<details id="{escape(anchor)}" class="eod-sec"{op}>'
            f'<summary>{escape(title)}</summary>{body}</details>')


_PERIOD_LABELS = [("daily", "Daily"), ("weekly", "Weekly (WTD)"), ("mtd", "MTD"),
                  ("ytd", "YTD")]


def performance_table_html(buckets):
    """Daily/Weekly/MTD/YTD rows: Realized | Closed (W-L) | Win% | Opened.

    A period whose bucket is None was not read (the captured book's YTD when
    the service sent no totals): its row is dashes, never zeros."""
    buckets = buckets or {}
    rows = []
    for key, label in _PERIOD_LABELS:
        if key in buckets and buckets[key] is None:
            rows.append(f"<tr><td><b>{escape(label)}</b></td>"
                        + "<td>—</td>" * 4 + "</tr>")
            continue
        b = buckets.get(key) or {}
        wl = f'{int(b.get("wins", 0))}-{int(b.get("losses", 0))}'
        rows.append(
            "<tr>"
            f"<td><b>{escape(label)}</b></td>"
            f'<td class="{_pn_class(b.get("realized"))}">{_money(b.get("realized"))}</td>'
            f'<td>{int(b.get("closed", 0))} ({wl})</td>'
            f'<td>{_pct(b.get("win_rate"))}</td>'
            f'<td>{int(b.get("opened", 0))}</td>'
            "</tr>")
    return _table(["Period", "Realized P/L", "Closed (W-L)", "Win %", "Opened"],
                  rows, empty="No activity.")


def breakdown_table_html(rows):
    """A breakdown table: Group | Trades | Open | Closed | Realized | Win%."""
    body = []
    for r in rows or []:
        body.append(
            "<tr>"
            f"<td>{escape(str(r.get('group', '—')))}</td>"
            f"<td>{int(r.get('trades', 0))}</td>"
            f"<td>{int(r.get('open', 0))}</td>"
            f"<td>{int(r.get('closed', 0))}</td>"
            f'<td class="{_pn_class(r.get("realized"))}">{_money(r.get("realized"))}</td>'
            f'<td>{_pct(r.get("win_rate"))}</td>'
            "</tr>")
    return _table(["Group", "Trades", "Open", "Closed", "Realized P/L", "Win %"],
                  body, empty="No trades.")


# ----------------------------------------------------------------------------- #
# Trade ideas: Ledger rows booked with source == "trade_idea"
# ----------------------------------------------------------------------------- #
def _is_idea(trade) -> bool:
    return isinstance(trade, dict) and trade.get("source") == "trade_idea"


#: The shadow ideas' ``source`` (``options_svc/idea_shadow.py``): picked and booked
#: after a scan, never posted. They are their own book here, beside the posted ideas.
SHADOW_SOURCE = "idea_shadow"

#: The vetted shadow ideas' ``source`` (``options_svc/idea_vetted.py``): the pick made
#: with the market-context vetoes, booked only when it differs from the hourly's.
#: Its own book here, never mixed into the shadow ideas' total.
VETTED_SOURCE = "idea_vetted"


def rows_of(trades, source) -> list:
    """The Ledger rows booked with ``source``, and nothing else."""
    return [t for t in trades or [] if isinstance(t, dict) and t.get("source") == source]


#: Ledger rows that are measurements rather than the user's own trades: the posted
#: ideas, the daily SPY condor (``source == "daily_condor"``) and the shadow ideas
#: (``source == "idea_shadow"``, never posted, so not in the ideas table either) and
#: the vetted shadow picks (``source == "idea_vetted"``, the same).
_MEASURED_SOURCES = ("trade_idea", "daily_condor", "idea_shadow", "idea_vetted")


def split_ledger(trades):
    """(manual, ideas): the Ledger's rows split by ``source``. An idea row is
    identified by ``source == "trade_idea"`` and nothing else; a daily-condor row
    is in neither list (it is not the user's trade, and not an idea)."""
    manual, ideas = [], []
    for t in trades or []:
        if _is_idea(t):
            ideas.append(t)
        elif not (isinstance(t, dict) and t.get("source") in _MEASURED_SOURCES):
            manual.append(t)
    return manual, ideas


# The trade-idea tables' words. ``tools/weekly_idea_review.py`` prints its report
# with these same helpers and headers (it imports this module), so the /eod
# section and the weekly review cannot word one trade two ways.
EXIT_REASON_WORDS = {"TARGET": "Target reached", "STOP": "Stopped out",
                     "TRAIL": "Trailing stop", "EXPIRED": "Expired",
                     "MANUAL": "Closed by hand"}
# The Ledger's own money convention: an entry is + for a credit received and -
# for a debit paid; an exit is what closing cost a credit trade, or what closing
# brought in for a debit trade.
IDEA_ENTRY_COL = "Entry (+ credit received, − debit paid)"
IDEA_EXIT_COL = "Exit (credit trade: paid to close; debit trade: received)"


def reason_words(reason) -> str:
    """An exit reason in whole words; an unknown one as written, none as "—"."""
    if not reason:
        return "—"
    return EXIT_REASON_WORDS.get(reason, str(reason))


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def held_words(hours) -> str:
    """A holding time in whole words: "1 day 3 hours" from a day on, "2 hours 5
    minutes" under it; a zero part is left out ("1 day", "1 hour", "0 minutes")."""
    if hours is None:
        return "—"
    mins = int(round(hours * 60))
    days, rem = divmod(mins, 1440)
    if days:
        parts = [_plural(days, "day")]
        parts += [_plural(rem // 60, "hour")] if rem // 60 else []
    else:
        parts = [_plural(rem // 60, "hour")] if rem // 60 else []
        parts += [_plural(rem % 60, "minute")] if rem % 60 or not parts else []
    return " ".join(parts)


def _held(start, end) -> str:
    """How long a trade was held, in whole words (:func:`held_words`)."""
    a, b = _ct_naive(start), _ct_naive(end)
    if a is None or b is None or b < a:
        return "—"
    return held_words((b - a).total_seconds() / 3600.0)


def _idea_row(t, now):
    posted_ts = t.get("idea_posted") or t.get("entry_time")
    posted = _ct_naive(posted_ts)
    is_open = str(t.get("status") or "").upper() == "OPEN"
    qty = _num(t.get("quantity"), 1)
    mae_pnl = _num(t.get("mae_pnl"))
    max_loss = _num(t.get("max_loss_per"))
    mae_pct = (mae_pnl / (max_loss * 100) * 100
               if mae_pnl is not None and max_loss else None)
    return {
        "posted": posted.strftime("%H:%M") if posted else "—",
        "symbol": t.get("symbol"),
        "strategy": t.get("strategy"),
        # the display name the idea card carried, stored at booking; Tier 1 has
        # no map of its own from the structure key
        "structure": t.get("idea_label") or t.get("strategy"),
        "grade": t.get("idea_grade"),
        "entry": _num(t.get("entry_credit_total")),
        "exit": None if is_open else _num(t.get("exit_debit_total")),
        "reason": t.get("exit_reason"),
        "held": _held(posted_ts, now if is_open else t.get("exit_time")),
        "mae": mae_pnl * qty if mae_pnl is not None else None,
        "mae_pct": mae_pct,
        "pnl": _num(t.get("unrealized_pnl") if is_open else t.get("realized_pnl")),
        "status": "OPEN" if is_open else "CLOSED",
        "_posted": posted_ts,
        "_exit": t.get("exit_time"),
    }


def idea_rows(trades, today, now=None, *, source="trade_idea") -> dict:
    """The trade-idea Ledger rows as display dicts in three lists:
    ``posted_today`` (any state), ``closed_today_earlier`` (closed today, posted
    on an earlier day) and ``open`` (every open idea, at its last mark). ``now``
    is a naive Central datetime; an open row is held up to it. ``source`` picks
    the book: the posted ideas, ``SHADOW_SOURCE`` for the shadow picks, or
    ``VETTED_SOURCE`` for the vetted picks (whose ``idea_posted`` is the time the
    shadow picked it)."""
    now = now or dt.datetime.now(_CT).replace(tzinfo=None)
    iso = today.isoformat()
    out = {"posted_today": [], "closed_today_earlier": [], "open": []}
    for t in rows_of(trades, source):
        r = _idea_row(t, now)
        posted_d = _date_of(r["_posted"])
        if posted_d == iso:
            out["posted_today"].append(r)
        if r["status"] == "OPEN":
            out["open"].append(r)
        elif _date_of(r["_exit"]) == iso and posted_d != iso:
            out["closed_today_earlier"].append(r)
    for rows, key in ((out["posted_today"], "_posted"),
                      (out["closed_today_earlier"], "_exit"),
                      (out["open"], "_posted")):
        rows.sort(key=lambda r: _ct_naive(r[key]) or dt.datetime.min)
    return out


_IDEA_COLS = ["Posted", "Symbol", "Structure", "Grade", IDEA_ENTRY_COL,
              IDEA_EXIT_COL, "Reason", "Held", "MAE $", "MAE % of max loss", "P/L"]

#: Each idea book's words. A shadow pick was never posted, so its tables say
#: "Picked" where the posted ideas say "Posted".
_IDEA_WORDS = {
    "trade_idea": {"when": "Posted", "none": "No trade ideas yet.",
                   "today": "No trade ideas posted today.",
                   "earlier": "No earlier trade ideas closed today.",
                   "open": "No open trade ideas."},
    SHADOW_SOURCE: {"when": "Picked", "none": "No shadow ideas yet.",
                    "today": "No shadow ideas picked today.",
                    "earlier": "No earlier shadow ideas closed today.",
                    "open": "No open shadow ideas."},
    VETTED_SOURCE: {"when": "Picked", "none": "No vetted ideas yet.",
                    "today": "No vetted ideas picked today.",
                    "earlier": "No earlier vetted ideas closed today.",
                    "open": "No open vetted ideas."},
}


def _idea_table(rows, empty, when="Posted") -> str:
    body = []
    for r in rows:
        pct = r["mae_pct"]
        body.append(
            "<tr>"
            + _cell(r["posted"]) + _cell(r["symbol"]) + _cell(r["structure"])
            + _cell(r["grade"] or "—")
            + _cell(_money(r["entry"]))
            + _cell("open" if r["status"] == "OPEN" else _money(r["exit"]))
            + _cell(reason_words(r["reason"])) + _cell(r["held"])
            + f'<td class="{_pn_class(r["mae"])}">{_money(r["mae"])}</td>'
            + _cell("—" if pct is None else f"{pct:.2f}%")
            + f'<td class="{_pn_class(r["pnl"])}">{_money(r["pnl"])}</td>'
            + "</tr>")
    return _table([when] + _IDEA_COLS[1:], body, empty=empty)


def idea_section(paper_trades_cache, today, now=None, *, source="trade_idea") -> str:
    """The detail report's "Trade ideas" section (or, with ``source=SHADOW_SOURCE``,
    its "Shadow ideas" section): today's ideas, the ones closed today from earlier
    days, the open ones at their last mark, then closed P/L for the day / week /
    month. The open trades' unrealized total is its own line and never enters
    those period totals."""
    words = _IDEA_WORDS[source]
    trades = (paper_trades_cache.get("trades")
              if isinstance(paper_trades_cache, dict) else None)
    ideas = rows_of(trades, source)
    if not ideas:
        return f'<p class="none">{escape(words["none"])}</p>'
    rows = idea_rows(ideas, today, now=now, source=source)
    buckets = period_buckets(normalize_trades(ideas, kind="ledger"), today)
    totals = " · ".join(
        f'{escape(label)} <span class="{_pn_class(b["realized"])}">'
        f'{_money(b["realized"])}</span> ({b["closed"]} closed)'
        for label, b in ((lbl, buckets[k]) for k, lbl in
                         (("daily", "Day"), ("weekly", "Week"), ("mtd", "Month"))))
    unreal = [r["pnl"] for r in rows["open"] if r["pnl"] is not None]
    unreal_total = sum(unreal) if unreal else None
    when = words["when"]
    return (
        f"<h3>{when} today</h3>"
        + _idea_table(rows["posted_today"], words["today"], when)
        + f"<h3>Closed today, {when.lower()} earlier</h3>"
        + _idea_table(rows["closed_today_earlier"], words["earlier"], when)
        + "<h3>Open now</h3>"
        + _idea_table(rows["open"], words["open"], when)
        + f'<p class="summary-line">Closed P/L: {totals}</p>'
        + '<p class="summary-line">Open trades, unrealized: '
        f'<span class="{_pn_class(unreal_total)}">{_money(unreal_total)}</span> '
        f'({len(rows["open"])} open; not in the totals above)</p>'
    )


TRADE_IDEAS_NOTE = (
    "Every posted trade idea, booked on the Paper Ledger and not held to its risk "
    "limits. Realized profit and the closed count include only trades that have "
    "closed; the Opened column counts every idea by the day it was posted, open "
    "ones too."
)

SHADOW_IDEAS_NOTE = (
    "Every shadow idea: a new Strong trade picked after a scan, booked on the "
    "Paper Ledger and marked like a posted idea, but never posted. It never takes "
    "the posted idea's trade, so it can be measured against the posted ideas. "
    "Realized profit and the closed count include only trades that have closed."
)

VETTED_IDEAS_NOTE = (
    "Every vetted idea: the pick made after dropping the candidates the market "
    "contradicts, booked on the Paper Ledger and marked like a posted idea, but "
    "only when it differs from the hourly pick (which a veto removed). It is never "
    "posted and is its own book, never added to the shadow ideas. Realized profit "
    "and the closed count include only trades that have closed."
)


# ----------------------------------------------------------------------------- #
# Per-book performance (shared by summary + detail)
# ----------------------------------------------------------------------------- #
def _books(snap):
    """[(label, norm_trades, now_snapshot)] for each book.

    Five of them: the manual paper book (the Ledger without its trade-idea
    rows), the captured signals scored from 2026-09-01, the trade ideas booked
    on the Ledger, and the shadow ideas and the vetted ideas booked beside them. All but the manual
    book pass ``None`` for the snapshot because none has an account behind it -
    they are TRACKING books,
    and ``_book_now_line`` already renders nothing for an absent snapshot rather
    than inventing an equity."""
    snap = snap or {}
    trades = (snap.get("paper_trades") or {}).get("trades")
    manual, ideas = split_ledger(trades)
    led = normalize_trades(manual, kind="ledger")
    idea_norm = normalize_trades(ideas, kind="ledger")
    shadow_norm = normalize_trades(rows_of(trades, SHADOW_SOURCE), kind="ledger")
    vetted_norm = normalize_trades(rows_of(trades, VETTED_SOURCE), kind="ledger")
    cap = normalize_trades((snap.get("captured_perf") or {}).get("rows"),
                           kind="captured")
    return [
        ("Manual paper", led, (snap.get("paper_account") or {}).get("snapshot")),
        ("Captured signals", cap, None),
        ("Trade ideas", idea_norm, None),
        ("Shadow ideas", shadow_norm, None),
        ("Vetted ideas", vetted_norm, None),
    ]


def _book_now_line(snapshot):
    """Point-in-time figures from a book's snapshot (defensive; '' when absent)."""
    s = snapshot if isinstance(snapshot, dict) else {}
    if not s:
        return ""
    return (
        '<p class="book-now">'
        f'Equity {_money(s.get("equity"))} · '
        f'Session P/L <span class="{_pn_class(s.get("session_pnl"))}">{_money(s.get("session_pnl"))}</span> · '
        f'Open unrealized <span class="{_pn_class(s.get("open_unrealized"))}">{_money(s.get("open_unrealized"))}</span> · '
        f'{int(_num(s.get("open_count"), 0))} open'
        "</p>"
    )


# ⚠ Captured figures assume ONE contract, because a captured signal is never
# sized - ``/desk`` refuses to print a quantity for one on the grounds that a
# printed number would be inventing a position. Without this line a -$1,251
# month reads as an account loss rather than as what it is: the scanner's picks
# scored under the auto-manage rules.
CAPTURED_BASIS_NOTE = (
    "Figures assume ONE contract per signal - a captured signal is never sized. "
    "These are the scanner's picks scored under the auto-manage rules, not "
    "trades that were taken."
)


def _captured_ytd(snap):
    """The captured book's year-to-date bucket, or None (a row of dashes).

    The service sends it as TOTALS (``captured_perf.ytd``): the rows it sends
    reach back about five weeks, so a year-to-date summed from them would be a
    month's figure under a year's label."""
    y = ((snap or {}).get("captured_perf") or {}).get("ytd")
    if not isinstance(y, dict) or _num(y.get("closed")) is None:
        return None
    return {"realized": _num(y.get("realized")),
            "closed": int(_num(y.get("closed"), 0)),
            "wins": int(_num(y.get("wins"), 0)),
            "losses": int(_num(y.get("losses"), 0)),
            "win_rate": _num(y.get("win_rate")),
            "opened": int(_num(y.get("opened"), 0))}


def _book_slug(label):
    """Deterministic anchor slug from a book label ('Manual paper' → 'manual')."""
    return label.split()[0].lower()


def _performance_block(snap, today):
    """One ``<details>`` performance section per book (manual, captured, ideas).

    Returns ``(toc_entries, sections_html)`` so callers can both link to and
    render the per-book performance — identical in the summary and the detail."""
    toc_entries, sections = [], []
    for label, norm, now_snap in _books(snap):
        anchor = "perf-" + _book_slug(label)
        toc_entries.append((anchor, label))
        buckets = period_buckets(norm, today)
        if label == "Captured signals":
            buckets["ytd"] = _captured_ytd(snap)
        body = _book_now_line(now_snap) + performance_table_html(buckets)
        if label == "Captured signals":
            body += f'<p class="book-note">{escape(CAPTURED_BASIS_NOTE)}</p>'
        elif label == "Trade ideas":
            body += f'<p class="book-note">{escape(TRADE_IDEAS_NOTE)}</p>'
        elif label == "Shadow ideas":
            body += f'<p class="book-note">{escape(SHADOW_IDEAS_NOTE)}</p>'
        elif label == "Vetted ideas":
            body += f'<p class="book-note">{escape(VETTED_IDEAS_NOTE)}</p>'

        sections.append(details_section(anchor, f"{label} — performance", body))
    return toc_entries, "".join(sections)


# ----------------------------------------------------------------------------- #
# Whole-report fragments
# ----------------------------------------------------------------------------- #
def detail_fragment(snap: dict, today=None) -> str:
    snap = snap or {}
    today = today or dt.datetime.now(_CT).date()

    perf_toc, perf_html = _performance_block(snap, today)

    brk_parts = []
    for label, norm, _now in _books(snap):
        brk_parts.append(f"<h3>{escape(label)}</h3>")
        for sub_label, key in (("By strategy", "strategy"),
                               ("By 0-DTE / Swing", "trade_type"),
                               ("By status", "status")):
            brk_parts.append(f"<h4>{escape(sub_label)}</h4>")
            brk_parts.append(breakdown_table_html(breakdown_rows(norm, key)))
    breakdowns_html = "".join(brk_parts)

    nav = toc([
        ("performance", "Performance"),
        ("breakdowns", "Breakdowns"),
        ("trades", "Trades"),
        ("scanner", "Scanner"),
        ("captured", "Captured"),
        ("captured-closed", "Captured closed"),
        ("trade-ideas", "Trade ideas"),
        ("shadow-ideas", "Shadow ideas"),
        ("vetted-ideas", "Vetted ideas"),
    ])

    parts = [
        '<div class="eod-report">',
        f"<h1>EOD Detailed Report — {escape(str(snap.get('date', '')))}</h1>",
        f'<div class="meta">Generated {escape(str(snap.get("generated_at", "")))}</div>',
        nav,
        details_section("performance", "Performance", perf_html),
        details_section("breakdowns", "Breakdowns", breakdowns_html),
        details_section(
            "trades", "Paper Trades",
            paper_section(snap.get("paper_trades"), snap.get("paper_account"))),
        details_section("scanner", "Scanner Signals", scanner_section(snap.get("scan"))),
        details_section("captured", "Captured Signals",
                        captured_section(snap.get("captured"))),
        details_section("captured-closed", "Captured — closed today",
                        captured_closed_section(snap.get("captured_closed"))),
        details_section("trade-ideas", "Trade ideas",
                        idea_section(snap.get("paper_trades"), today)),
        details_section("shadow-ideas", "Shadow ideas",
                        idea_section(snap.get("paper_trades"), today,
                                     source=SHADOW_SOURCE)),
        details_section("vetted-ideas", "Vetted ideas",
                        idea_section(snap.get("paper_trades"), today,
                                     source=VETTED_SOURCE)),
        "</div>",
    ]
    return "".join(parts)


def _count(d, *keys) -> int:
    cur = d
    for k in keys:
        if not isinstance(cur, dict):
            return 0
        cur = cur.get(k)
    return len(cur) if isinstance(cur, list) else 0


def _tile(k, v, cls="") -> str:
    return (f'<div class="tile"><div class="k">{escape(k)}</div>'
            f'<div class="v {cls}">{v}</div></div>')


def summary_fragment(snap: dict, detail_href: str, today=None) -> str:
    snap = snap or {}
    today = today or dt.datetime.now(_CT).date()
    scan = snap.get("scan") or {}
    n_scan = _count(scan, "signals_0dte") + _count(scan, "signals_swing")
    n_cap = _count(snap.get("captured") or {}, "signals")
    # The user's own Ledger rows; the trade ideas are their own book and tile.
    led = snap.get("paper_trades")
    led = led.get("trades") if isinstance(led, dict) else None
    n_paper = len(split_ledger(led if isinstance(led, list) else None)[0])
    acct = (snap.get("paper_account") or {}).get("snapshot") or {}
    session_pnl = acct.get("session_pnl")
    books = {label: n for label, n, _s in _books(snap)}
    idea_day = period_buckets(books["Trade ideas"], today)["daily"]
    shadow_day = period_buckets(books["Shadow ideas"], today)["daily"]
    vetted_day = period_buckets(books["Vetted ideas"], today)["daily"]
    tiles = "".join([
        _tile("Paper session P/L", _money(session_pnl), _pn_class(session_pnl)),
        _tile("Scanner signals", n_scan),
        _tile("Captured signals", n_cap),
        _tile("Paper trades", n_paper),
        _tile("Trade idea P/L today",
              f'{_money(idea_day["realized"])} · {idea_day["closed"]} closed',
              _pn_class(idea_day["realized"])),
        _tile("Shadow idea P/L today",
              f'{_money(shadow_day["realized"])} · {shadow_day["closed"]} closed',
              _pn_class(shadow_day["realized"])),
        _tile("Vetted idea P/L today",
              f'{_money(vetted_day["realized"])} · {vetted_day["closed"]} closed',
              _pn_class(vetted_day["realized"])),
    ])
    perf_toc, perf_html = _performance_block(snap, today)
    nav = toc(perf_toc + [("captured-closed", "Captured closed")])
    closed_html = details_section(
        "captured-closed", "Captured — closed today",
        captured_closed_section(snap.get("captured_closed")))
    return (
        '<div class="eod-report">'
        f"<h1>EOD Summary — {escape(str(snap.get('date', '')))}</h1>"
        f'<div class="meta">Generated {escape(str(snap.get("generated_at", "")))}</div>'
        f'<div class="tiles">{tiles}</div>'
        "<h2>Performance</h2>"
        f'{nav}'
        f'{perf_html}'
        f'{closed_html}'
        f'<p><a href="{escape(detail_href)}">View detailed report →</a></p>'
        "</div>"
    )


# ----------------------------------------------------------------------------- #
# Snapshot + archive
# ----------------------------------------------------------------------------- #
# {snapshot key: cache view} — the ONE list, so ``has_data`` cannot come to
# check a different set of views than ``read_snapshot`` reads.
_CACHE_VIEWS = {
    "scan": "options:scan",
    "captured": "options:captured",
    "captured_closed": "options:captured_closed",
    "captured_perf": "options:captured_perf",
    "paper_trades": "options:paper_trades",
    "paper_account": "options:paper_account",
}


def read_snapshot() -> dict:
    """Snapshot the current Redis caches into one dict for the builders."""
    now = dt.datetime.now(_CT)
    snap = {
        "date": now.strftime("%Y-%m-%d"),
        "generated_at": now.strftime("%Y-%m-%d %H:%M CT"),
    }
    for key, view in _CACHE_VIEWS.items():
        snap[key] = bus_client.read(view) or {}
    return snap


def _ct_today() -> str:
    """Current CT trading date as YYYY-MM-DD (matches the app's CT clock)."""
    return dt.datetime.now(_CT).strftime("%Y-%m-%d")


def archive_dates(root) -> list[str]:
    """Dated archive subfolders (YYYY-MM-DD), newest first."""
    root = Path(root)
    if not root.is_dir():
        return []
    dates = [p.name for p in root.iterdir() if p.is_dir() and _DATE_RE.match(p.name)]
    return sorted(dates, reverse=True)


def archive_months(dates) -> list[dict]:
    """Archive dates grouped by calendar month, newest month first, each
    month's dates newest first: ``[{"key": "2026-10", "label": "October
    2026", "dates": [...]}]``. A string that is not a ``YYYY-MM-DD`` date is
    left out. PURE."""
    months: dict[str, list[str]] = {}
    for d in dates or ():
        if not isinstance(d, str) or not _DATE_RE.match(d):
            continue
        months.setdefault(d[:7], []).append(d)
    out = []
    for key in sorted(months, reverse=True):
        y, m = (int(x) for x in key.split("-"))
        out.append({"key": key,
                    "label": dt.date(y, m, 1).strftime("%B %Y"),
                    "dates": sorted(months[key], reverse=True)})
    return out


def month_options(months) -> dict[str, str]:
    """The Month dropdown's ``{key: label}``, each label carrying its report
    count ("October 2026 · 2 reports"). PURE."""
    out = {}
    for m in months or ():
        n = len(m["dates"])
        out[m["key"]] = f"{m['label']} · {n} report{'' if n == 1 else 's'}"
    return out


def pick_month(months, current) -> str | None:
    """The month to show: ``current`` while it still exists, else the newest.
    PURE."""
    keys = [m["key"] for m in months or ()]
    if current in keys:
        return current
    return keys[0] if keys else None


def day_label(date: str) -> str:
    """``2026-10-02`` → ``Fri Oct 2`` for an archive entry: the app's one day
    order (``fmt.day``, audit UI-06). PURE."""
    from pages import fmt
    return fmt.day(dt.date.fromisoformat(date), weekday=True)


def atomic_write_text(path: Path, text: str) -> None:
    """Write ``text`` to ``path`` atomically.

    Writes to a temp file in the SAME directory (so ``os.replace`` is a rename on
    the same filesystem, which is atomic), then replaces the target. A crash
    mid-write leaves the temp file, never a half-written ``path`` — so a
    concurrent reader (``/eod/file``) never serves a partial document.
    ``os.replace`` overwrites an existing target atomically, preserving the
    same-date-overwrite behavior. ``tools/weekly_idea_review.py`` writes its
    archive through this too; the folder must already exist.
    """
    fd, tmp_name = tempfile.mkstemp(
        dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp_name, path)  # atomic rename; overwrites any existing file
    except BaseException:
        # Best-effort cleanup of the temp file if the replace never happened.
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def write_archive(root, date: str, summary_doc: str, detail_doc: str) -> dict:
    """Write summary.html + detail.html into <root>/<date>/; return their paths.

    Each file is written atomically (temp file + ``os.replace``) so a crash
    mid-generate can never leave a half-written ``.html`` for ``/eod/file`` to
    serve. Same-date regeneration overwrites in place, atomically.
    """
    day = Path(root) / date
    day.mkdir(parents=True, exist_ok=True)
    summ, det = day / "summary.html", day / "detail.html"
    atomic_write_text(summ, summary_doc)
    atomic_write_text(det, detail_doc)
    return {"summary": summ, "detail": det}


def has_data(snap: dict) -> bool:
    """True when at least one cache view in ``snap`` carried a payload.

    An all-empty snapshot is not a quiet day — every builder here is defensive,
    so a stopped stack or a bus that answered nothing renders a full report of
    "No data" notes that looks exactly like a real one. The archive is written
    per DATE and overwrites in place, so a second run against a cold cache would
    replace the day's real report with that.

    ⚠ EVERY caller checks this first. The scheduled run always did
    (``tools/generate_eod_report.py``, which prints a REFUSED line and exits 1);
    the page's Generate button did NOT until 2026-09-20 — it called
    :func:`generate` with no snapshot at all — so one click while the stack was
    stopped silently destroyed that day's report. The gate is deliberately not
    inside :func:`generate`: the tool's ``--allow-empty`` is a real escape and a
    gate one layer down would take it away.
    """
    return any(bool(snap.get(k)) for k in _CACHE_VIEWS)


IDEA_PERFORMANCE_COMMAND = "site_idea_performance"


def idea_performance(snap: dict, today=None) -> dict:
    """The report's "Trade ideas - performance" rows as the public Ideas page's
    tile takes them: ``{"as_of": day, "periods": {daily|weekly|mtd|ytd: {realized,
    closed, wins, losses, win_rate}}}``. The SAME buckets the report prints."""
    today = today or _parse_date((snap or {}).get("date")) or dt.datetime.now(_CT).date()
    books = {label: norm for label, norm, _s in _books(snap)}
    buckets = period_buckets(books["Trade ideas"], today)
    return {"as_of": today.isoformat(),
            "periods": {k: {f: b[f] for f in ("realized", "closed", "wins",
                                              "losses", "win_rate")}
                        for k, b in buckets.items()}}


def send_idea_performance(snap: dict) -> bool:
    """Hand the report's Trade ideas rows to the options service, which writes
    them to the public Ideas page. Skipped when the Ledger view was not read (a
    tile of zeros would be a claim). Never raises: the report is already saved."""
    try:
        if not isinstance((snap or {}).get("paper_trades"), dict) \
                or "trades" not in snap["paper_trades"]:
            return False
        bus_client.request("options", {"type": IDEA_PERFORMANCE_COMMAND,
                                       "args": idea_performance(snap)})
        return True
    except Exception:  # noqa: BLE001 -- the archive is written; the tile keeps its last figures
        return False


def generate(snap: dict | None = None) -> dict:
    """Snapshot caches, build both standalone docs, write the dated archive.

    ``snap`` lets a caller reuse a snapshot it has already read — the scheduled
    run inspects one with :func:`has_data` before committing to write it, and a
    second ``read_snapshot()`` here would both cost a round trip and mean the
    bytes examined were not the bytes written.
    """
    snap = read_snapshot() if snap is None else snap
    date = snap["date"]
    summary_doc = wrap_document(
        summary_fragment(snap, "detail.html"), EOD_CSS, f"EOD Summary {date}")
    detail_doc = wrap_document(
        detail_fragment(snap), EOD_CSS, f"EOD Detail {date}")
    write_archive(ARCHIVE_ROOT, date, summary_doc, detail_doc)
    send_idea_performance(snap)
    return {"date": date}


# ----------------------------------------------------------------------------- #
# Thin page functions (logic lives in the tested builders above)
# ----------------------------------------------------------------------------- #
# Generate is a DESTRUCTIVE action: the archive holds one copy per date and
# ``write_archive`` replaces it in place, so it confirms like every other
# destructive control in the app.
GENERATE_TITLE = "Replace the saved report for today?"
GENERATE_BODY = ("Generate rebuilds today's saved report from the live caches "
                 "and replaces the summary and detail files already in the "
                 "archive. The archive keeps one copy per date.")

# ⚠ The refusal NAMES what was missing. Every builder in this module degrades
# to a "no data" note, so an all-empty snapshot renders a complete-looking
# report - and writing that over the day's real one is the thing ``has_data``
# was written to stop.
COLD_CACHE_REFUSAL = (
    "Nothing was written: every options cache read came back empty, so the "
    "report would have said no data on every line. Today's saved files are "
    "untouched. Start the stack and try again.")

# ⚠ These two open TODAY's ARCHIVED file, which does not exist until Generate
# has written it — ``main._serve_eod_file`` answers "No report for that date —
# click Generate first." in the new tab it opens. The dependency is disclosed
# HERE, in a tooltip, rather than by disabling the button: nothing is lost by
# clicking (the page you are on is untouched, and the archive list below
# already shows which dates exist), and a disabled button would need a
# per-paint ``is_file()`` check — a second source of truth about the archive,
# free to disagree with the route's own.
OPEN_SUMMARY_TIP = ("Opens today's archived summary.html in a new browser tab. "
                    "Generate writes it.")
OPEN_DETAIL_TIP = ("Opens today's archived detail.html in a new browser tab. "
                   "Generate writes it.")

WEEKLY_TIP = ("The weekly review of the trade ideas, written after the close on "
              "the last trading day of each week.")

# The message over the region while the two documents are built and written.
GENERATING_TEXT = "Generating the report…"
READING_TEXT = "Reading the caches…"


# One saved report in the archive list: its day, then Summary and Detail links.
ARCHIVE_GRID = "w-full grid gap-2 grid-cols-[repeat(auto-fill,minmax(190px,1fr))]"
ARCHIVE_DAY = ("items-center justify-between gap-3 no-wrap rounded-[8px] border border-white/10 "
               "px-3 py-1.5 text-xs")
ARCHIVE_LINK = "text-[#8fb4ff] no-underline hover:underline"


def render() -> None:
    """Summary page: one header line, then a region holding the archive list
    and the in-app summary fragment.

    ⚠ NO ``view=`` and no freshness stamp. This page reads SIX cache views
    (``_CACHE_VIEWS``), so a stamp on any one of them would name the age of a
    key that is only part of what is on screen. The fragment's own
    "Generated … CT" meta line is this page's real freshness, and it stays.

    The three page actions live in ``head.actions`` — primary last, so Generate
    is rightmost — which also takes them OUT of the block a repaint replaces.
    """
    ui.add_css(EOD_CSS)
    archive = {"month": None}     # the Month picked, kept across repaints

    def _open_file(which: str) -> None:
        ui.navigate.to(f"/eod/file?date={_ct_today()}&which={which}", new_tab=True)

    with kit.page():
        head = kit.header(screen_names.name("/eod"))
        # ⚠ THREE labelled actions do not fit a phone, and the failure is silent.
        # kit.header's actions row is ``no-wrap`` and a Quasar button's own
        # content row WRAPS, so a button's min-content width is one word: at
        # 375px all three compressed to ~100px with the icon stacked ABOVE a
        # three-line label - the manuals.py finding, one row over, and the first
        # time it has bitten inside ``head.actions``. Letting the ROW wrap and
        # pinning each button to its own width is the same fix for the same
        # reason: this app is used from a phone.
        head.actions.classes(remove="no-wrap", add="flex-wrap justify-end")
        with head.actions:
            kit.button("Weekly idea review", kind="secondary", icon="date_range",
                       tooltip=WEEKLY_TIP,
                       on_click=lambda: ui.navigate.to("/eod/weekly")).classes("shrink-0")
            kit.button("Open summary file", kind="secondary", icon="open_in_new",
                       tooltip=OPEN_SUMMARY_TIP,
                       on_click=lambda: _open_file("summary")).classes("shrink-0")
            kit.button("Open detail file", kind="secondary", icon="open_in_new",
                       tooltip=OPEN_DETAIL_TIP,
                       on_click=lambda: _open_file("detail")).classes("shrink-0")
            kit.button("Generate", kind="primary", icon="play_arrow",
                       on_click=lambda: _open_generate()).classes("shrink-0")
        region = kit.region(READING_TEXT)

    def _paint(snap: dict) -> None:
        """Draw the archive list and the summary fragment from a snapshot ALREADY
        IN HAND. It takes one rather than reading one, so the document on screen
        after a Generate is the document that was archived."""
        region.content.clear()
        with region.content:
            _paint_archive(archive_months(archive_dates(ARCHIVE_ROOT)))
            ui.html(summary_fragment(snap, "/eod/detail"))

    def _paint_archive(months) -> None:
        """The saved reports, one month at a time: a Month dropdown, then that
        month's reports, each opening its summary or detail file in a new tab.
        It replaced one row of every date ever saved, which grew by a link a
        trading day and had become a wall. The month picked survives a
        Generate's repaint while it still exists."""
        if not months:
            return
        archive["month"] = pick_month(months, archive["month"])
        by_key = {m["key"]: m for m in months}
        with ui.column().classes(f"{theme.CARD} w-full gap-3"):
            sel = kit.select_field("Archive", month_options(months),
                                   value=archive["month"], width="w-64")
            days = ui.element("div").classes(ARCHIVE_GRID)

        def _paint_days() -> None:
            days.clear()
            with days:
                for d in by_key[archive["month"]]["dates"]:
                    with ui.row().classes(ARCHIVE_DAY):
                        ui.label(day_label(d)).classes(f"font-semibold {theme.LABEL}")
                        with ui.row().classes("gap-3 no-wrap"):
                            for which in ("summary", "detail"):
                                ui.link(which.capitalize(),
                                        f"/eod/file?date={d}&which={which}",
                                        new_tab=True).classes(ARCHIVE_LINK)

        @guard
        def _on_month(e) -> None:
            if e.value in by_key:
                archive["month"] = e.value
                _paint_days()

        sel.on_value_change(_on_month)
        _paint_days()

    @guard_async
    async def _repaint() -> None:
        """The first paint. ``read_snapshot`` is SIX sequential bus reads and
        ran on the event loop at page build; it crosses ``run.io_bound`` now, so
        the frame appears immediately with the region's spinner over it.

        ``or {}`` because ``run.io_bound`` answers ``None`` once the app is
        stopping — and every builder in this module is defensive about an empty
        snapshot anyway, so that degrades to the "no data" page rather than to a
        traceback on the way out."""
        region.busy.show()
        try:
            _paint(await run.io_bound(read_snapshot) or {})
        finally:
            region.busy.hide()

    @guard_async
    async def _generate_now() -> None:
        """Snapshot, CHECK it, then archive — in that order, on ONE read.

        ``has_data`` is the gate ``tools/generate_eod_report.py`` has always run
        and this button never did: it called ``generate()`` with no snapshot at
        all, so a click while the stack was stopped replaced the day's real
        report with an all-"no data" document that looks exactly like a real
        one. Reading the snapshot HERE is also what keeps the bytes examined and
        the bytes written the same bytes — a second read inside ``generate``
        would mean the gate passed on one snapshot and the archive got another.

        A refusal CLOSES the dialog and reports through a warn toast. That is
        the opposite of ``terminate.py``'s refused code, deliberately: there the
        reader can fix it in the dialog by typing a better one, and here they
        cannot — the only thing a still-open dialog would offer is a Generate
        that refuses identically. The toast opens by saying nothing was written.

        ⚠ The wait shows on the REGION, not on the Generate button. The block
        this replaces is the fragment, and ``kit.set_busy`` is not needed to
        stop a second run: ``kit.confirm`` holds its own re-entrancy latch for
        as long as this coroutine is awaited, and its dialog is modal until it
        returns.
        """
        region.busy.show(GENERATING_TEXT)
        try:
            snap = await run.io_bound(read_snapshot) or {}
            if not has_data(snap):
                kit.toast("warn", COLD_CACHE_REFUSAL)
                return                 # nothing written, so nothing to repaint
            await run.io_bound(generate, snap)
            # ``generate`` writes ``snap["date"]``, so reading the date back off
            # the snapshot reports the date that was written by construction -
            # and keeps the message out of io_bound's returns-None-while-
            # stopping path.
            kit.toast("ok", f"EOD report generated for {snap['date']}.")
            _paint(snap)
        except Exception as e:  # noqa: BLE001 - defensive: never crash the page
            kit.toast("error", f"Generate failed: {e}")
        finally:
            region.busy.hide()

    @guard
    def _open_generate() -> None:
        """Name the date whose files are about to be replaced.

        Set at OPEN time rather than at build: this dialog is built once and the
        page can outlive a midnight rollover, and a confirm naming yesterday
        while it replaces today is worse than one naming no date at all."""
        gen_dlg.body.text = (
            f"Generate rebuilds the saved report for {_ct_today()} from the "
            f"live caches and replaces the summary and detail files already in "
            f"the archive. The archive keeps one copy per date.")
        gen_dlg.open()

    # Built at render()'s OWN level, never inside the region's ``content``:
    # ``_paint`` clears that, and a dialog deletes itself with its slot.
    gen_dlg = kit.confirm(GENERATE_TITLE, GENERATE_BODY, confirm_text="Generate",
                          danger=True, on_confirm=_generate_now)

    ui.timer(0.1, _repaint, once=True)


def render_detail() -> None:
    """Detailed page: the in-app detail fragment from live caches.

    ⚠ The SECOND ``render()`` in this module, and easy to miss. Same frame and
    the same reasons: no ``view=`` and no stamp over six views, the fragment's
    own meta line is the freshness, and the six-read snapshot crosses
    ``run.io_bound`` instead of holding up the page build."""
    ui.add_css(EOD_CSS)
    with kit.page():
        kit.header("EOD Report — Detail")
        region = kit.region(READING_TEXT)

    @guard_async
    async def _repaint_detail() -> None:
        region.busy.show()
        try:
            snap = await run.io_bound(read_snapshot) or {}
            region.content.clear()
            with region.content:
                ui.html(detail_fragment(snap))
        finally:
            region.busy.hide()

    ui.timer(0.1, _repaint_detail, once=True)
