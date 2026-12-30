"""The public Symbol page's report worker: one visitor request -> Deep Dive and
AI Query for one symbol, or a refusal.

The public process puts ``{"symbol": <SYMBOL>}`` on ``cmd:reports_public``
(``webgui/bus_client.request_public_report``). This handler runs on its OWN
consumer loop (``make_app``'s ``extra_consumers``), so a visitor's report never
queues ahead of the owner's on ``cmd:trade``.

Every request ends in one outcome from ``shared.public_reports.OUTCOMES``, and
every refusal is decided BEFORE any Schwab call, in this order:

1. ``invalid``  the symbol fails the app's ticker allow-list;
2. ``expired``  the request waited longer than ``max_wait_sec``, or carries a
                stamp from the future - also the replay guard for a consumer
                group created at id 0;
3. ``cached``   reports younger than ``result_ttl_min`` exist;
4. ``no_data`` / ``error``  this symbol's last run failed within
                ``negative_ttl_min``: answered from memory;
5. ``budget``   the day's ``daily_budget`` of runs is spent.

Two things differ from the owner's own report, and nothing else does:

* **A stranger's request writes nothing to the volatility history.** The engine
  records the symbol in ``iv_history.db`` as it ranks it; here it is handed an
  in-memory copy of that symbol's rows, so the ranks are the same and the store
  only ever grows with what the owner's side recorded.
* **The one quotes switch is honoured** (``public_scan.show_leg_quotes``): off,
  the at-the-money straddle's price, and the implied move that is that price
  over the spot, are left out.

Design: docs/plans/2026-12-29-public-symbol-reports-design.md.
"""
from __future__ import annotations

import datetime as dt
import logging
import sqlite3
from zoneinfo import ZoneInfo

from services import _degrade
from services.trade_svc import compute
from shared import public_reports as pr
from shared import public_scan
from shared.symbols import clean_symbol

log = logging.getLogger(__name__)

CT = ZoneInfo("America/Chicago")
# A stamp this far in the FUTURE is refused as expired: it would never age out
# of the replay guard. A little skew between hosts is normal.
FUTURE_SKEW_SEC = 30
_IV_TABLES = ("iv_snapshots", "rv_history")


def _now() -> dt.datetime:
    """The current time in CT. A function so tests can pin the clock."""
    return dt.datetime.now(CT)


def _age_s(iso, now) -> float | None:
    """Seconds between an ISO stamp and ``now``, or None when unreadable."""
    try:
        when = dt.datetime.fromisoformat(str(iso))
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=dt.timezone.utc)
    return (now - when).total_seconds()


def _payload(bus, view) -> dict:
    env = bus.cache_get(pr.cache_key(view))
    return env.payload if env is not None and isinstance(env.payload, dict) else {}


def _within(iso, now, minutes) -> bool:
    age = _age_s(iso, now)
    return age is not None and 0 <= age < minutes * 60


# ── the day's count ──────────────────────────────────────────────────────────
# One consumer thread in one process is the only writer, so a plain
# read-modify-write is enough.

def _runs_today(bus, now) -> int:
    status = _payload(bus, pr.STATUS_VIEW)
    n = status.get("runs")
    if (status.get("date") != now.date().isoformat() or isinstance(n, bool)
            or not isinstance(n, int)):
        return 0
    return n


def _spend(bus, now) -> None:
    bus.cache_set(pr.STATUS_KEY, {"date": now.date().isoformat(),
                                  "runs": _runs_today(bus, now) + 1})


def _answer(bus, symbol, outcome, *, ran_at=None, prev=None) -> None:
    """Record how this request ended. ``failed_at`` survives a refusal, so
    asking again does not extend or forget the negative window."""
    lim = pr.limits()
    rec = {"outcome": outcome, "at": _now().isoformat()}
    if ran_at is not None and outcome not in pr.READY:
        rec["failed_at"], rec["failed"] = ran_at, outcome
    elif (prev or {}).get("failed_at") and outcome not in pr.READY:
        rec["failed_at"], rec["failed"] = prev["failed_at"], prev.get("failed")
    bus.cache_set(pr.cache_key(pr.answer_view(symbol)), rec,
                  ttl=max(lim["negative_ttl_min"], lim["result_keep_min"]) * 60)


# ── the reports ──────────────────────────────────────────────────────────────

def _scratch_iv_conn(symbol):
    """An in-memory volatility store holding only ``symbol``'s recorded rows."""
    from repo_paths import IV_HISTORY_DB
    from shared import iv_history as ivh
    mem = ivh.init_db(":memory:")
    if not IV_HISTORY_DB.exists():
        return mem
    src = sqlite3.connect(f"{IV_HISTORY_DB.resolve().as_uri()}?mode=ro", uri=True)
    try:
        for table in _IV_TABLES:
            cols = [r[1] for r in mem.execute(f"PRAGMA table_info({table})")]
            names = ", ".join(cols)
            rows = src.execute(f"SELECT {names} FROM {table} WHERE symbol = ?",
                               (symbol,)).fetchall()
            mem.executemany(f"INSERT INTO {table} ({names}) VALUES "
                            f"({', '.join('?' * len(cols))})", rows)
        mem.commit()
    finally:
        src.close()
    return mem


def without_quotes(result) -> dict:
    """``result`` less the figures read off a contract's own quote: every
    expiration's at-the-money straddle and the implied move that is that price
    over the spot (a visitor could turn one back into the other). The takeaways
    are written again from what is left, because one of them states the move."""
    from services.trade_svc.deepdive import engine
    blank = {"straddle": None, "implied_move_pct": None}
    opts = dict(result.get("options") or {})
    if isinstance(opts.get("expirations"), list):
        opts["expirations"] = [{**e, **blank} for e in opts["expirations"]]
    if isinstance(opts.get("front"), dict):
        opts["front"] = {**opts["front"], **blank}
    if "implied_move_pct" in opts:
        opts["implied_move_pct"] = None
    return {**result, "options": opts,
            "takeaways": engine.build_takeaways(
                result["technicals"], result["fundamentals"], opts,
                result.get("ranks"))}


def build(symbol):
    """``{"symbol", "html", "markdown"}`` for one symbol, or None when the
    engine could not read it."""
    from services.trade_svc.deepdive import chat_prompt, engine
    result, sym = compute._deep_dive_result(
        symbol, open_conn=lambda: _scratch_iv_conn(engine.normalize_symbol(symbol)))
    if not result:
        return None
    if not public_scan.show_leg_quotes():
        result = without_quotes(result)
    html = engine.render_html(
        result["symbol"], result["quote"], result["technicals"],
        result["fundamentals"], result["options"], result["takeaways"],
        result["ranks"])
    template = chat_prompt.find_template().read_text(encoding="utf-8")
    return {"symbol": sym, "html": html,
            "markdown": chat_prompt.build_prompt(result, template)}


# ── the handler ──────────────────────────────────────────────────────────────

def handle(bus, command) -> None:
    """Answer one ``cmd:reports_public`` request. Never raises for a bad one."""
    now = _now()
    lim = pr.limits()
    args = getattr(command, "args", None)
    symbol = clean_symbol(args.get("symbol") if isinstance(args, dict) else None)
    if symbol is None:
        log.info("public report refused: invalid symbol")   # no key to answer on
        return

    prev = _payload(bus, pr.answer_view(symbol))
    age = _age_s(getattr(command, "ts", None), now)
    if age is not None and (age > lim["max_wait_sec"] or age < -FUTURE_SKEW_SEC):
        outcome = "expired"
    elif _within(_payload(bus, pr.result_view(symbol)).get("built_at"), now,
                 lim["result_ttl_min"]):
        outcome = "cached"
    elif _within(prev.get("failed_at"), now, lim["negative_ttl_min"]):
        outcome = prev.get("failed") if prev.get("failed") in pr.OUTCOMES else "error"
    elif _runs_today(bus, now) >= lim["daily_budget"]:
        outcome = "budget"
    else:
        # Spent BEFORE the run, so a crash mid-run cannot overspend the day.
        _spend(bus, now)
        outcome = _run(bus, symbol, lim)
        _answer(bus, symbol, outcome, ran_at=_now().isoformat())
        return
    _answer(bus, symbol, outcome, prev=prev)


def _run(bus, symbol, lim) -> str:
    try:
        reports = build(symbol)
        if reports is None:
            return "no_data"
        bus.cache_set(pr.cache_key(pr.result_view(symbol)),
                      {**reports, "built_at": _now().isoformat()},
                      ttl=lim["result_keep_min"] * 60)
        return "done"
    except Exception:  # noqa: BLE001 - one visitor's report must not kill the loop
        _degrade.degraded("trade.reports_public", detail=symbol)
        return "error"
