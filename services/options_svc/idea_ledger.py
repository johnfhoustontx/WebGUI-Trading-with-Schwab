"""Each posted hourly trade idea, booked into the Paper Ledger (trades.db).

The idea is the card exactly as posted: ``build_row`` turns the ``trade_idea.normalize``
dict into a Ledger row from the idea's own numbers (its entry cash with commission in,
its max loss and profit, its legs) and nothing is re-priced or re-derived from a chain.
The row is marked ``source = "trade_idea"`` - the one thing that identifies it.

``book`` is deliberately NOT ``compute.create_paper_trade``: it takes no risk-cap rung
and refuses no structure by name. The Ledger's caps and its tradeable-structure list
govern what a person sends to Paper; an idea is a posted call being measured, and a
call the caps would have refused is exactly the one the weekly review must still see.
It does hold ``BOOK_LOCK`` like every other writer of the book.

``mark_cycle`` is the idea book's own 5-minute pass (design section 3): settle an
expired row at its legs' intrinsic value, otherwise mark it from real option quotes
(``structure_marks.reprice``, the per-leg pricer the tracked structures use), keep
its worst point, and close it at its stop or target AT THE MARK'S VALUE. The user's
own Ledger passes never see an idea row, so nothing else ever closes one.

Imports nothing from ``compute`` (the file has a line-count ceiling).
"""
import datetime as _dt
import logging
import sys
import uuid
from zoneinfo import ZoneInfo

from repo_paths import OPTIONS_SCANNER

if str(OPTIONS_SCANNER) not in sys.path:
    sys.path.insert(0, str(OPTIONS_SCANNER))

import paper_engine  # noqa: E402
import paper_lock as _paper_lock  # noqa: E402  (the one lock for both paper books)
import paper_trader  # noqa: E402
import signal_recommender  # noqa: E402  (the profit trail)
import signal_repricer  # noqa: E402
import structure_marks  # noqa: E402
import trades_db  # noqa: E402

from services import _degrade, _proxy  # noqa: E402
from services.options_svc import site_ideas  # noqa: E402
from shared import paper_limits  # noqa: E402
from shared import trade_mgmt as _trade_mgmt  # noqa: E402  (the profit trail's switch)
from shared.numeric import parsed_finite as _finite  # noqa: E402

log = logging.getLogger(__name__)

SOURCE = "trade_idea"
#: The daily 0-DTE iron condor's rows (``daily_condor.py``). Not an idea - the weekly
#: review never reads one - but booked past the caps and closed only by this file's
#: 5-minute cycle, exactly as an idea row is.
CONDOR_SOURCE = "daily_condor"
#: The quality-triggered ideas booked IN SHADOW (``idea_shadow.py``): never posted,
#: so not an idea - the site, the weekly review and the banner never read one - but
#: booked and closed exactly as an idea row is, so the two can be compared.
SHADOW_SOURCE = "idea_shadow"
#: The vetted shadow's picks (``idea_vetted.py``): the hourly pool with the candidates
#: the market contradicts dropped, booked only when the pick differs from the hourly's.
#: Never posted, never an idea; booked and closed as a shadow row is.
VETTED_SOURCE = "idea_vetted"
#: Every Ledger row the user's own passes (caps, equity, reprice, manage, expiry,
#: the action list) leave alone, and ``mark_cycle`` marks, stops and settles.
SELF_MANAGED_SOURCES = frozenset({SOURCE, CONDOR_SOURCE, SHADOW_SOURCE,
                                  VETTED_SOURCE})
_MULT = 100.0                  # one contract = 100 shares; entry_credit is per share
_CT = ZoneInfo("America/Chicago")


def is_idea(trade) -> bool:
    """A Ledger row that came from a posted idea. The source column, and nothing else."""
    return bool(isinstance(trade, dict) and trade.get("source") == SOURCE)


def is_self_managed(trade) -> bool:
    """A Ledger row this module's cycle owns: a posted idea, a daily condor or a
    shadow idea. The
    user's own Ledger passes skip it; ``is_idea`` stays the narrower "a posted idea"
    the weekly review and the site's results read."""
    return bool(isinstance(trade, dict) and trade.get("source") in SELF_MANAGED_SOURCES)


def site_rows() -> dict:
    """``{site_ideas.ledger_key: row}`` for every posted-idea row, open or closed:
    what the public site's results read (``site_ideas.refresh``), so a card there
    shows the Ledger's own status and P&L. A daily condor is not an idea and is
    never in it."""
    return {site_ideas.ledger_key(t.get("symbol"), t.get("idea_posted")): t
            for t in paper_trader.get_all_trades()
            if is_idea(t) and t.get("idea_posted")}


def show_mark(trade) -> None:
    """Put an OPEN self-managed row's recorded mark on it as ``unrealized_pnl`` (the
    mark is per contract). No chain is read, so it holds outside the session too; no
    mark recorded yet leaves it blank."""
    mark = trade.get("last_mark_pnl")
    if is_self_managed(trade) and (trade.get("status") or "").upper() == "OPEN" and mark is not None:
        trade["unrealized_pnl"] = round(mark * int(trade.get("quantity") or 1), 2)


def levels(idea, cfg):
    """``(target_pnl, stop_pnl)`` in dollars per contract, positive; either may be None.

    The same numbers the public results use (``site_ideas.exit_levels``). A debit
    structure the rules give no stop gets ``cfg["debit_stop_frac"]`` of its debit, so
    every idea that cost money has a loss line to be measured against."""
    facts = site_ideas.entry_facts(idea, posted=None)
    target, stop = site_ideas.exit_levels(facts) if facts else (None, None)
    cash = _finite(idea.get("entry_cash"))
    if stop is None and cash is not None and cash < 0:
        stop = round(cfg["debit_stop_frac"] * -cash, 2)
    return target, stop


def _strikes(legs, strategy) -> dict:
    """``short_strike`` / ``long_strike`` / ``width`` (and the call side of an iron
    condor) read off the idea's legs. A credit spread's two legs; the condor's four."""
    def pick(side, kind):
        return next((lg["strike"] for lg in legs
                     if lg["side"] == side and lg["kind"] == kind), None)

    if strategy == "PCS":
        short_k, long_k = pick("short", "put"), pick("long", "put")
    elif strategy == "CCS":
        short_k, long_k = pick("short", "call"), pick("long", "call")
    elif strategy == "IC":
        short_k, long_k = pick("short", "put"), pick("long", "put")
        return {"short_strike": short_k, "long_strike": long_k,
                "width": None if short_k is None or long_k is None
                else round(abs(short_k - long_k), 2),
                "call_short": pick("short", "call"), "call_long": pick("long", "call")}
    else:
        return {}
    return {"short_strike": short_k, "long_strike": long_k,
            "width": None if short_k is None or long_k is None
            else round(abs(short_k - long_k), 2)}


def build_row(idea, now, cfg, source=SOURCE) -> dict:
    """The Ledger row for ``idea`` posted at ``now``. Pure: no store, no clock.
    ``source`` is ``SOURCE`` for a posted idea, ``SHADOW_SOURCE`` for a shadow pick."""
    qty = int(cfg["quantity"])
    cash = float(idea["entry_cash"])                  # per contract, signed, commission in
    max_loss, max_profit = idea.get("max_loss"), idea.get("max_profit")
    stamp = now.isoformat(timespec="seconds")
    target, stop = levels(idea, cfg)
    debit = cash < 0
    row = {
        "trade_id": str(uuid.uuid4())[:8], "mode": "PAPER", "status": "OPEN",
        "symbol": idea["symbol"], "strategy": idea["type"],
        "trade_type": idea.get("trade_type") or "",
        "expiration": idea["expiration"], "dte_at_entry": idea.get("dte"),
        "quantity": qty, "legs": idea["legs"],
        "entry_credit": round(cash / _MULT, 4),
        "entry_credit_total": round(cash * qty, 2),
        "direction": "DEBIT" if debit else None,
        "entry_debit": round(-cash, 2) if debit else None,
        "entry_debit_total": round(-cash * qty, 2) if debit else None,
        "max_loss_per": None if max_loss is None else round(max_loss / _MULT, 4),
        "max_loss_total": None if max_loss is None else round(max_loss * qty, 2),
        "max_profit_total": None if max_profit is None else round(max_profit * qty, 2),
        "unbounded": max_profit is None,
        "breakeven": " / ".join(str(b) for b in (idea.get("breakevens") or [])),
        "underlying_at_entry": idea.get("spot"),
        "entry_time": stamp,
        "notes": {SHADOW_SOURCE: "Shadow idea",
                  VETTED_SOURCE: "Vetted idea"}.get(source, "Trade idea"),
        "source": source, "idea_id": idea.get("id"), "idea_posted": stamp,
        "idea_grade": idea.get("grade"), "idea_score": idea.get("score"),
        "idea_label": idea.get("label"),
        "target_pnl": target, "stop_pnl": stop, "mae_pnl": 0.0,
        "entry_source": "card",
        # paper_trader's event log and trade_tracker_client._payload subscript these
        # on every row; a debit has none (as in paper_trader._create_debit_trade)
        "short_strike": None, "long_strike": None, "width": None,
    }
    row.update(_strikes(idea["legs"], idea["type"]))
    return row


@_paper_lock.serialized
def book(idea, now, *, source=SOURCE) -> dict:
    """Book ``idea`` as an OPEN Ledger row, once per post.

    ``{"status": "booked" | "duplicate" | "disabled", "trade_id": str | None}``. The
    post is identified by ``(idea id, post time)`` across every row, open or closed,
    so a retry of the same post books nothing, while the same idea posted on a later
    day is a second trade. No cap is evaluated and no structure refused.

    ``source=SHADOW_SOURCE`` books a shadow pick (``idea_shadow.py``). It is not
    stopped by ``[idea_trades] enabled``, which stops booking posted ideas only; the
    shadow has its own switch, read by its caller. ``source=VETTED_SOURCE`` books the
    vetted pick (``idea_vetted``) the same way, under its own switch."""
    cfg = paper_limits.idea_trades()
    if source == SOURCE and not cfg["enabled"]:
        return {"status": "disabled", "trade_id": None}
    # The live ticket's opening size for this trade (a posted idea or a shadow
    # pick alike), off the idea's own max loss (one contract, commission in);
    # ``build_row`` stays pure and reads the result.
    qty = paper_limits.booking_quantity(cfg, idea.get("max_loss"))
    row = build_row(idea, now, {**cfg, "quantity": qty}, source=source)
    for t in paper_trader.get_all_trades():
        if t.get("idea_id") == row["idea_id"] and t.get("idea_posted") == row["idea_posted"]:
            return {"status": "duplicate", "trade_id": None}
    paper_trader.add_trade(row)
    return {"status": "booked", "trade_id": row["trade_id"]}


# ── the 5-minute cycle ──────────────────────────────────────────────────────
# Every figure below is PER CONTRACT (``structure_marks.pnl_of``'s basis), the same
# as ``target_pnl`` / ``stop_pnl``; only ``realized_pnl`` is scaled by quantity.

def _stamp(when) -> str:
    return when.isoformat(timespec="seconds")


def _lower_mae(row, pnl, stamp) -> None:
    """Move the worst point down to ``pnl`` when it is worse. It only ever falls, and
    stays at the booked 0.0 while no mark has gone negative."""
    worst = _finite(row.get("mae_pnl"))
    if pnl < (0.0 if worst is None else worst):
        row["mae_pnl"], row["mae_at"] = round(pnl, 2), stamp


def _raise_mfe(row, pnl, stamp) -> None:
    """Move the best point up to ``pnl`` when it is better. It only ever rises,
    and is unset (None) until the first mark."""
    best = _finite(row.get("mfe_pnl"))
    if best is None or pnl > best:
        row["mfe_pnl"], row["mfe_at"] = round(pnl, 2), stamp


def _trail_hit(row, pnl, when) -> bool:
    """Has this mark given back enough from the row's best to close it on the
    profit trail (``[protect] ledger_self_managed``)?"""
    if not _trade_mgmt.protect()["ledger_self_managed"]:
        return False
    qty = int(row.get("quantity") or 1)
    mp = _finite(row.get("max_profit_total"))
    ctx = {"strategy": row.get("strategy"), "direction": row.get("direction"),
           "entry_credit": row.get("entry_credit"),
           "entry_debit": row.get("entry_debit"),
           "max_profit": mp / qty if mp is not None and qty > 0 else None,
           "unrealized_pnl": pnl,
           **signal_recommender.protect_inputs("ledger_self_managed",
                                               row.get("mfe_pnl"), when)}
    return signal_recommender.protect_only(ctx)["code"] == "TRAIL_STOP"


def apply_mark(t, pnl, when):
    """``(row, "STOP" | "TARGET" | "TRAIL" | None)``: ``t`` with this mark recorded.

    The stop is checked FIRST, so a mark that satisfies both lines is a stop. Each
    line is inclusive, and a line that is not set (None) never fires. The profit
    trail (``TRAIL``, config/trade_mgmt.toml ``[protect]``) is checked last, on
    the best mark so far including this one. Pure but for reading that config."""
    row, stamp = dict(t), _stamp(when)
    row["last_mark_pnl"], row["last_mark_at"] = round(pnl, 2), stamp
    _lower_mae(row, pnl, stamp)
    _raise_mfe(row, pnl, stamp)
    stop, target = _finite(row.get("stop_pnl")), _finite(row.get("target_pnl"))
    if stop is not None and pnl <= -stop:
        return row, "STOP"
    if target is not None and pnl >= target:
        return row, "TARGET"
    if _trail_hit(row, pnl, when):
        return row, "TRAIL"
    return row, None


def exit_debit_of(t, value) -> float:
    """``value`` (a cost to close a share, ``structure_marks``' convention: NEGATIVE
    for a long position worth money) in the Ledger's own ``exit_debit`` convention:
    the debit PAID to close a credit row, the value RECEIVED for a debit row
    (``entry_credit < 0``), as ``paper_trader.close_paper_trade`` stores it."""
    entry = _finite(t.get("entry_credit"))
    return -value if entry is not None and entry < 0 else value


def close_row(t, value, reason, when) -> dict:
    """``t`` closed at ``value`` (a cost to close a share, ``structure_marks``'
    convention). PURE. ``exit_debit`` is stored in the Ledger's convention
    (``exit_debit_of``); ``realized_pnl`` is ``pnl_of(t, value) x qty`` either way.

    EXPIRED for ``reason == "EXPIRED"``, CLOSED otherwise. No closing commission is
    taken: the idea's entry cash already carries the round trip, open and close
    (``test_exit_commission_basis``)."""
    qty = int(t.get("quantity") or 1)
    pnl = structure_marks.pnl_of(t, value)
    if pnl is None:
        raise ValueError(f"no P&L for {t.get('trade_id')} at {value!r}")
    debit = exit_debit_of(t, value)
    row = dict(t)
    row.update({
        "status": "EXPIRED" if reason == "EXPIRED" else "CLOSED",
        "exit_time": _stamp(when), "exit_reason": reason,
        "exit_debit": debit, "exit_debit_total": round(debit * _MULT * qty, 2),
        "realized_pnl": round(pnl * qty, 2),
    })
    return row


def manual_close(t, debit, when=None) -> dict:
    """``t`` closed by hand at the ``debit`` the Paper Ledger page's prompt took, as
    exit reason ``MANUAL`` (the review counts that as "closed by hand"). PURE.

    ``debit`` is the page's positive price: the debit paid to close a credit row,
    the value received for a debit row, which is ``exit_debit_of``'s inverse, so the
    stored ``exit_debit`` is the number typed in both cases. ``when`` is now in
    Central time unless given. The close is a mark too: a closing P&L below the
    worst point so far lowers it, as a settlement does."""
    entry = _finite(t.get("entry_credit"))
    value = -debit if entry is not None and entry < 0 else debit
    when = when if when is not None else _dt.datetime.now(_CT)
    row = dict(t)
    pnl = structure_marks.pnl_of(t, value)
    if pnl is not None:
        _lower_mae(row, pnl, _stamp(when))
    return close_row(row, value, "MANUAL", when)


def _write_mark(row) -> None:
    """Write an OPEN row's new mark without a ``trade_events`` row: a mark is not a
    trade event, and one every 5 minutes per open idea would flood the log. A close
    or an expiry goes through ``paper_trader.update_trade`` (event + untrack)."""
    conn = trades_db.connect()
    try:
        trades_db.update_trade(conn, row["trade_id"], row)
        conn.commit()
    finally:
        conn.close()


def _settle(t, client, today, now_ct) -> str:
    """Settle an expired row at its legs' intrinsic value on the shared settlement
    price. No price (or a two-expiry row, which has no intrinsic close) defers it."""
    sp = paper_engine.settlement_underlying(client, t.get("symbol"), t.get("expiration"),
                                            today)
    value = None if sp is None else structure_marks.expiry_value(
        {**t, "legs_json": t.get("legs")}, sp)
    pnl = None if value is None else structure_marks.pnl_of(t, value)
    if pnl is None:
        log.warning("idea EXPIRY DEFERRED %s %s %s: no settlement value",
                    t.get("trade_id"), t.get("symbol"), t.get("expiration"))
        return "skipped"
    row = dict(t)
    _lower_mae(row, pnl, _stamp(now_ct))
    paper_trader.update_trade(t["trade_id"], close_row(row, value, "EXPIRED", now_ct))
    return "settled"


def _mark(t, client, now_ct):
    """Mark one row and close it on its stop or target. ``"skipped"`` (the row left
    exactly as it was) when there is no mark: a mark that cannot be made is never a
    zero. Returns the counts it adds to."""
    rep = structure_marks.reprice({**t, "legs_json": t.get("legs")}, client, now_ct.date())
    value = (rep or {}).get("current_value")
    pnl = None if (rep or {}).get("error") else structure_marks.pnl_of(t, value)
    if pnl is None:
        return ("skipped",)
    row, hit = apply_mark(t, pnl, now_ct)
    if not hit:
        _write_mark(row)
        return ("marked",)
    paper_trader.update_trade(t["trade_id"], close_row(row, value, hit, now_ct))
    return ("marked", "closed")


@_paper_lock.serialized
def mark_cycle(now_ct, client=None, *, settle_only=False) -> dict:
    """One pass over the OPEN self-managed rows (ideas and daily condors): ``{"marked", "closed", "settled", "skipped"}``.

    Per row, in order: settle it when ``paper_engine.should_settle`` says it is due;
    otherwise mark it (``settle_only`` stops here: the 15:05 CT settle slot calls it
    that way, after the close, when a quote is not a market). A row that raises is
    a degrade and counts as skipped; the pass goes on. ``[idea_trades] enabled``
    is NOT read here: off stops booking only, so rows already booked are still
    marked and settled until they close and never stay stuck open."""
    counts = {"marked": 0, "closed": 0, "settled": 0, "skipped": 0}
    client = client if client is not None else _proxy.schwab_py_client
    today = now_ct.date().isoformat()
    rows = [t for t in paper_trader.get_all_trades()
            if is_self_managed(t) and (t.get("status") or "").upper() == "OPEN"]
    if rows and not settle_only:
        signal_repricer.prune_chain_cache()     # structure_marks fetches through it
    for t in rows:
        try:
            if paper_engine.should_settle(t.get("expiration"), today, now_ct):
                done = (_settle(t, client, today, now_ct),)
            elif settle_only:
                continue
            else:
                done = _mark(t, client, now_ct)
        except Exception:  # noqa: BLE001 - one bad row never costs the others
            _degrade.degraded("options.idea_ledger.mark_cycle", detail=t.get("trade_id"))
            done = ("skipped",)
        for key in done:
            counts[key] += 1
    if any(counts.values()):
        log.info("idea marks: %s", counts)
    return counts
