"""
paper_engine.py - Portfolio paper-trading orchestration
Version: 1.0.0
Last Updated: 2026-06-03

Per-cycle entry scan + position management for the Portfolio tab. RTH-gated.
Reuses signal_db (source), paper_broker (fills), paper_account_db (state),
signal_repricer + signal_recommender (exits), paper_trader (settlement).

Version 1.0.0 Changes:
- Initial implementation
"""
import json
import logging
import math
import sys as _sys
from datetime import datetime, date, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

_sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # repo root
from shared import structures as _structures  # noqa: E402
from shared import sectors as _sectors  # noqa: E402
from shared import market_calendar as _mc  # noqa: E402
from shared.symbols import schwab_symbol as _schwab_symbol  # noqa: E402 - SPX -> $SPX

import config_paper
import paper_sizing
import paper_concentration
import paper_account_db
import paper_lock
import signal_repricer
import signal_recommender
import scanner_engine
import paper_broker as _default_broker
from commissions import round_trip_commission

log = logging.getLogger("paper_engine")

TZ = ZoneInfo("America/Chicago")
MULTIPLIER = 100

# True regular trading hours for placing/closing paper orders: 08:30-15:00 CT.
# scanner_engine.is_market_hours() DEFAULTS to the scanner's 08:00-15:15
# operating window, which INCLUDES premarket — wrong for order placement, since
# paper fills must only use live RTH quotes (never premarket/stale data).
RTH_START_H, RTH_START_M = 8, 30
RTH_END_H, RTH_END_M = 15, 0


def in_trading_window(now=None):
    """True only during true regular trading hours (08:30-15:00 CT) on a trading
    day. The engine itself is market-hours-agnostic; the UI calls this to gate
    when entry/manage cycles may run, so fills never use premarket/stale quotes.
    Position MANAGEMENT (closing) uses this full window."""
    return scanner_engine.is_market_hours(
        now, start_h=RTH_START_H, start_m=RTH_START_M,
        end_h=RTH_END_H, end_m=RTH_END_M)


def in_entry_window(now=None):
    """Like in_trading_window but also excludes the first OPEN_BUFFER_MIN minutes
    after the open — opening-auction quotes are unreliable and produce garbage
    fills. New ENTRIES use this; management still uses the full RTH window."""
    if not in_trading_window(now):
        return False
    if now is None:
        now = datetime.now(TZ)
    open_dt = now.replace(hour=RTH_START_H, minute=RTH_START_M,
                          second=0, microsecond=0)
    return now >= open_dt + timedelta(minutes=config_paper.OPEN_BUFFER_MIN)


#############################################
# [PAPER] AUDIT LOG
#############################################

def _ensure_file_logging():
    """Attach a file handler to the shared 'paper_engine' logger once so every
    [PAPER] order/fill/reject line is persisted to logs/paper_engine.log. The
    broker logs to the same logger name, so its lines land here too. Idempotent."""
    if any(isinstance(h, logging.FileHandler) for h in log.handlers):
        return
    try:
        log_dir = Path(__file__).parent / "logs"
        log_dir.mkdir(exist_ok=True)
        fh = logging.FileHandler(log_dir / "paper_engine.log", encoding="utf-8")
        fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        log.addHandler(fh)
        if log.level == logging.NOTSET:
            log.setLevel(logging.INFO)
    except Exception:
        log.exception("could not attach paper_engine file handler")


_ensure_file_logging()

# Recommendations that DON'T block a new entry. None/"" = no mark yet (new signal).
ELIGIBLE_RECS = (None, "", "HOLD")

# Scanner types this cycle must never auto-open, however eligible the signal
# looks. They are TRACKED (marked, closed, fed to the nightly calibration) but
# entered by hand only. See the refusal in run_entry_cycle for why.
#
# ``0DTE_STRUCT`` / ``SWING_STRUCT`` are the Market Scanner's structures that are
# not credit spreads (straddles, butterflies, calendars, backspreads, the
# Directional tab's single legs): recorded so their outcomes can be measured,
# never traded here. The structure allow-list in run_entry_cycle is the second,
# independent guard on the same door.
_NO_AUTO_ENTRY_TYPES = ("INCOME",) + _structures.TRACKED_SCANNER_TYPES


#############################################
# ENTRY ELIGIBILITY (pure)
#############################################

def is_eligible(signal, min_score=None):
    """A captured signal is eligible to auto-open when its entry_score clears
    the bar AND its latest recommendation is not CUT / not already at target."""
    if min_score is None:
        min_score = config_paper.MIN_ENTRY_SCORE
    if (signal.get("entry_score") or 0) < min_score:
        return False
    return signal.get("recommendation") in ELIGIBLE_RECS


#############################################
# ORDER RECORDING HELPERS
#############################################

def _order_row(order, resp, status, reject_reason=None):
    """Build a paper_orders row from an order dict + optional broker response."""
    r = resp or {}
    filled = status == "FILLED"
    return {
        "signal_id": order.get("signal_id"),
        "ts": r.get("enteredTime") or datetime.now(TZ).isoformat(),
        "symbol": order.get("symbol"),
        "side": order.get("side"),
        "strategy": order.get("strategy"),
        "legs": json.dumps(order.get("legs", [])),
        "quantity": order.get("quantity"),
        "order_type": r.get("orderType"),
        "limit_price": order.get("limit_price"),
        "status": status,
        "fill_price": r.get("price") if filled else None,
        "fill_ts": r.get("closeTime") if filled else None,
        "reject_reason": reject_reason,
        "response_json": json.dumps(resp) if resp else "{}",
    }


def _record_order(db_path, order, resp):
    """Insert an order row mirroring the broker response. Returns order_id."""
    status = resp["status"]
    reason = resp.get("statusDescription") if status != "FILLED" else None
    return paper_account_db.insert_order(db_path, _order_row(order, resp, status, reason))


def _record_reject(db_path, sig, side, reason):
    """Record a rejection that never reached the broker (e.g. RISK_TOO_HIGH,
    INSUFFICIENT_BUYING_POWER)."""
    order = {"signal_id": sig["signal_id"], "symbol": sig["symbol"], "side": side,
             "strategy": sig["strategy"], "quantity": 0,
             "limit_price": sig.get("entry_credit"), "legs": []}
    return paper_account_db.insert_order(db_path, _order_row(order, None, "REJECTED", reason))


#############################################
# ENTRY CYCLE
#############################################


def _log_capped(seen, symbol, reason):
    """Log a concentration block once per (symbol, reason) per cycle.

    ⚠ This journal line is the ONLY trace a concentration breach leaves — the
    refusal is deliberately invisible in the UI (see ``paper_concentration``'s
    header), so the visible symptom is a good signal that never opens. A sector
    reason therefore names the BUCKET as well: which sector filled up is the part
    an operator can act on, and a bucket printed as ``?SYMBOL`` is
    ``shared.sectors`` saying that name has no sector in ``config/sectors.toml``
    — the one way the map's coverage gaps surface without a second counter.
    """
    key = (symbol, reason)
    if key in seen:
        return
    seen.add(key)
    detail = ""
    if reason in (paper_concentration.SECTOR_POSITION_CAP,
                  paper_concentration.SECTOR_RISK_CAP):
        detail = f" [{_sectors.group_key(symbol)}]"
    log.info("%s SKIPPED %s %s%s (concentration cap)",
             _default_broker.PREFIX, symbol, reason, detail)


def _deployment_equity(db_path):
    """Denominator for the book-wide deployment cap (gap assessment B3), or None.

    ``session_start_equity`` — and this is its FIRST reader. The field was written
    correctly and consumed by nothing, its own comment in ``paper_account_db``
    saying so and that it was "about storing the correct number for the first
    reader". It is the right denominator here for two reasons beyond being free:
    it already includes ``equity_at_cost`` (share lots are committed capital), and
    being fixed for the session it gives a STABLE ceiling — a live-equity
    denominator would loosen the cap as unrealized P&L ticks up and tighten it on
    a blip, so how much the book may commit would depend on the minute you asked.
    Intraday losses are the session drawdown halt's job, and the live-equity
    version of sizing is its own recommendation (B8).

    Falls back to the live ``cash + reserved + lots`` sum for an account that has
    not rolled a session yet, and to None when even that is unreadable — None
    SKIPS the cap rather than refusing every trade. Never raises: the cap must not
    be able to cost the cycle.
    """
    try:
        acct = paper_account_db.get_account(db_path) or {}
        equity = acct.get("session_start_equity")
        if equity and float(equity) > 0:
            return float(equity)
        return ((acct.get("cash") or 0.0) + (acct.get("buying_power_reserved") or 0.0)
                + (paper_account_db.equity_at_cost(db_path) or 0.0)) or None
    except Exception:
        log.warning("deployment-cap equity unreadable - cap skipped", exc_info=True)
        return None


@paper_lock.serialized
def run_entry_cycle(client, now_date, signals, broker=None, db_path=None):
    """Open new paper positions from eligible captured signals. RTH gating is the
    caller's responsibility; this opens nothing when the account is halted."""
    broker = broker or _default_broker
    # Fresh quotes: drop cached chains so fills reflect the current market.
    signal_repricer.prune_chain_cache()
    paper_account_db.roll_session_if_needed(db_path, now_date)
    if paper_account_db.get_account(db_path)["halted"]:
        return
    # A cap can block the same name on every signal in a cycle; log each
    # (symbol, reason) once so a concentrated scan does not bury the log.
    capped_seen = set()
    for sig in signals:
        # ⚠ The Income Window is a SCREEN, not a feed, and this cycle reads every
        # open captured signal with no type filter — so recording that board
        # (gap assessment C1) would have turned a hand-picked shortlist into an
        # auto-traded one. "Screen or feed?" is an open product decision, and the
        # page promises the current answer: "Nothing here is traded
        # automatically. The board is a shortlist; the button is yours to press."
        #
        # Refused by TYPE, not by shape: most income candidates are ordinary
        # PCS/CCS spreads that the sizer would accept without complaint. An
        # absent scanner_type still opens — that is every pre-C1 row.
        if str(sig.get("scanner_type") or "").strip().upper() in _NO_AUTO_ENTRY_TYPES:
            continue
        # Second guard, by STRUCTURE, and an allow-list: everything below - the
        # sizer, the order, the fill check - is written for a credit spread or an
        # iron condor. Anything else is not this cycle's to open, whatever type
        # it was recorded under and however complete its fields look. Skipped
        # WITHOUT an order row: nothing about the signal is the Account's
        # business, and a REJECTED row would read as a trade it considered.
        if not _structures.is_account_auto_entry(sig.get("strategy")):
            continue
        if not is_eligible(sig):
            continue
        sid = sig["signal_id"]
        # Evaluate each signal at most once: skip if it already has ANY recorded
        # order (filled OR rejected). Prevents both re-opening a closed signal
        # and re-rejecting an un-sizeable one every cycle (the reject-churn flood).
        if paper_account_db.has_order_for_signal(db_path, sid):
            continue
        # Concentration caps. Checked BEFORE the broker call with added_risk 0
        # so a name already at its position/expiry limit costs no round-trip,
        # then again on the real fill below where the dollar risk is known.
        # A breach SKIPS without recording an order: the condition is transient
        # (see paper_concentration's header) and an order row would make
        # has_order_for_signal blacklist the signal for good.
        book = paper_account_db.fetch_open_positions(db_path)
        capped = paper_concentration.concentration_reject(
            book, sig["symbol"], sig["expiration"], 0.0,
            equity=_deployment_equity(db_path))
        if capped:
            _log_capped(capped_seen, sig["symbol"], capped)
            continue
        try:
            # The width the RISK is measured across - an iron condor's wider
            # wing, never the put wing its row's ``width`` field carries.
            width = paper_sizing.risk_width(sig)
            qty, max_loss_per = paper_sizing.size_contracts(sig["entry_credit"], width)
            if qty < 1:
                _record_reject(db_path, sig, "SELL_TO_OPEN", "RISK_TOO_HIGH")
                log.info("%s REJECTED %s RISK_TOO_HIGH (1 contract > risk cap)",
                         _default_broker.PREFIX, sig["symbol"])
                continue
            order = {"signal_id": sid, "symbol": sig["symbol"], "side": "SELL_TO_OPEN",
                     "strategy": sig["strategy"], "short_strike": sig["short_strike"],
                     "long_strike": sig["long_strike"], "call_short": sig.get("call_short"),
                     "call_long": sig.get("call_long"), "expiration": sig["expiration"],
                     "quantity": qty, "limit_price": sig["entry_credit"], "legs": []}
            resp = broker.submit_order(order, client)
            if resp["status"] != "FILLED":
                _record_order(db_path, order, resp)
                continue
            fill = resp["price"]
            # Reject garbage opening-auction fills: a real credit spread never
            # fills at a near-zero / negative net credit.
            if fill < config_paper.MIN_FILL_CREDIT:
                _record_reject(db_path, sig, "SELL_TO_OPEN", "LOW_CREDIT")
                log.info("%s REJECTED %s LOW_CREDIT (fill %.2f < %.2f)",
                         _default_broker.PREFIX, sig["symbol"], fill,
                         config_paper.MIN_FILL_CREDIT)
                continue
            # Re-size on the ACTUAL fill credit. The pre-fill size above uses the
            # scanner's optimistic mid and only screens out hopeless signals; the
            # real fill (often much worse, e.g. an IC filled at bid/ask vs mid)
            # determines true per-contract risk. Sizing off the fill is what keeps
            # realized risk within MAX_RISK_PER_TRADE.
            qty, max_loss_per = paper_sizing.size_contracts(fill, width)
            if max_loss_per <= 0:
                _record_reject(db_path, sig, "SELL_TO_OPEN", "DEGENERATE_FILL")
                log.warning("%s REJECTED %s DEGENERATE_FILL (fill %.2f >= width %.2f)",
                            _default_broker.PREFIX, sig["symbol"], fill, width)
                continue
            if qty < 1:
                _record_reject(db_path, sig, "SELL_TO_OPEN", "RISK_TOO_HIGH")
                log.info("%s REJECTED %s RISK_TOO_HIGH (fill %.2f, 1 contract > risk cap)",
                         _default_broker.PREFIX, sig["symbol"], fill)
                continue
            max_loss_total = round(max_loss_per * qty, 2)
            capped = paper_concentration.concentration_reject(
                book, sig["symbol"], sig["expiration"], max_loss_total,
                equity=_deployment_equity(db_path))
            if capped:
                _log_capped(capped_seen, sig["symbol"], capped)
                continue
            if max_loss_total > paper_account_db.get_account(db_path)["cash"]:
                _record_reject(db_path, sig, "SELL_TO_OPEN", "INSUFFICIENT_BUYING_POWER")
                log.info("%s REJECTED %s INSUFFICIENT_BUYING_POWER (need %.2f)",
                         _default_broker.PREFIX, sig["symbol"], max_loss_total)
                continue
            order["quantity"] = qty   # persist the re-sized qty actually opened
            oid = _record_order(db_path, order, resp)
            paper_account_db.reserve_buying_power(db_path, max_loss_total)
            paper_account_db.insert_position(db_path, {
                "signal_id": sid, "symbol": sig["symbol"], "strategy": sig["strategy"],
                "short_strike": sig["short_strike"], "long_strike": sig["long_strike"],
                "call_short": sig.get("call_short"), "call_long": sig.get("call_long"),
                "width": sig["width"], "expiration": sig["expiration"],
                "dte_at_entry": sig.get("dte_at_entry", 0), "quantity": qty,
                "entry_credit": fill, "entry_order_id": oid, "max_loss_per": max_loss_per,
                "max_loss_total": max_loss_total, "entry_ts": resp["enteredTime"],
                # The delta the trade was SIZED for. The drift stop measures
                # against it; without it every position fell to the absolute
                # ceiling, which is too tight for a rich short and far too loose
                # for a cheap one. Absent stays None, never 0.0.
                "entry_short_delta": sig.get("entry_short_delta")})
            log.info("%s OPENED %s %s x%s credit %.2f BP %.2f", _default_broker.PREFIX,
                     sig["symbol"], sig["strategy"], qty, fill, max_loss_total)
        except Exception:
            log.exception("%s entry failed for %s", _default_broker.PREFIX, sig.get("symbol"))
            continue


#############################################
# MANAGE CYCLE
#############################################

def _trade_view(pos):
    """A position row reshaped to the dict signal_repricer / signal_recommender
    expect (entry_credit + legs)."""
    return {
        "symbol": pos["symbol"], "strategy": pos["strategy"],
        "expiration": pos["expiration"], "short_strike": pos["short_strike"],
        "long_strike": pos["long_strike"], "call_short": pos.get("call_short"),
        "call_long": pos.get("call_long"), "entry_credit": pos["entry_credit"],
    }


def _dte_remaining(expiration, now_date):
    try:
        return (date.fromisoformat(expiration) - date.fromisoformat(now_date)).days
    except (TypeError, ValueError):
        log.warning("could not parse expiration %r; treating as far-dated", expiration)
        return 99


def _position_legs(pos):
    """Leg count for commission: 1 for a cash-secured put, 4 for an iron condor
    (call side present), else 2 for a vertical.

    The single-leg cases are deferred to ``is_cash_secured_put`` /
    ``is_covered_call`` rather than restated here, so the two structures in this
    book that have a single leg are recognised by ONE definition each — the same
    ones the assignment and called-away paths use.

    ⚠ A covered call MUST be tested before the ``call_short`` fallback below.
    That fallback reads a call-side strike as "this is an iron condor", and a
    covered call stores its strike in exactly that field — so without the branch
    a one-leg position would be charged FOUR legs of commission, on both the
    open and the called-away settlement.
    """
    if is_cash_secured_put(pos) or is_covered_call(pos):
        return 1
    return 4 if pos.get("call_short") is not None else 2


def net_realized_pnl(gross, pos, qty, *, expired):
    """Realized P&L (dollars) net of the position's lifecycle option commission.

    A managed close (BUY_TO_CLOSE) pays commission on BOTH the open and the close
    (round-trip = per-leg rate x legs x qty x 2); an OTM expiration pays only the
    opening commission (a spread that expires is not actively closed), i.e. half
    the round-trip. Folding the whole lifecycle fee into the realized figure at
    close makes both the stored position row AND account cash net-of-fees (``_close``
    writes both from this one value), so the scorecard reflects true P&L.
    Defensive: any failure returns ``gross`` unchanged — commission math must never
    break a close.
    """
    try:
        rt = round_trip_commission(_position_legs(pos), pos.get("symbol"), qty)
        commission = round(rt / 2.0, 2) if expired else round(rt, 2)
        return round(gross - commission, 2)
    except Exception:  # pragma: no cover - defensive
        return gross


def _close(db_path, pos, exit_debit, exit_order_id, realized_pnl, reason, status):
    """Close a position, release its reserved buying power, and realize P&L.

    ``realized_pnl`` is expected NET of commission (see ``net_realized_pnl``); it is
    written to both the position row and account cash, keeping equity consistent.

    Returns True when it closed the position. ⚠ False means the row was no
    longer OPEN - another writer closed it first - and NOTHING was changed: no
    row, no buying power, no P&L. A caller with follow-on steps (shares to
    assign, a commission to book, a roll to reopen) must stop on False. The
    three writes are one transaction (``close_position_and_settle``).
    """
    closed = paper_account_db.close_position_and_settle(
        db_path, pos["position_id"], exit_debit=exit_debit,
        exit_order_id=exit_order_id, realized_pnl=realized_pnl, exit_reason=reason,
        exit_ts=datetime.now(TZ).isoformat(), status=status,
        release_amount=pos["max_loss_total"])
    if not closed:
        log.warning("%s close skipped: position %s is no longer OPEN (%s)",
                    _default_broker.PREFIX, pos.get("position_id"), reason)
    return closed


# ── Assignment ─────────────────────────────────────────────────────────────
# A cash-secured short put is the ONLY structure in this book that settles into
# shares, and it is identified BOTH structurally and by strategy because each
# test is ambiguous on its own. Structure alone is not enough: `short_strike` /
# `long_strike` hold the CALL strikes for a CCS (see
# `signal_repricer.intrinsic_value`), so "one strike, no long leg, no call side"
# equally describes a naked short CALL, which assigns stock SHORT rather than
# long. The strategy string alone is not enough either: it would assign a row
# someone later stored with a long leg attached. A spread that finishes in the
# money settles its legs against each other and produces no shares — that is the
# negative case `test_an_expiring_spread_does_not_produce_shares` pins.
#
# ⚠ Two spellings already exist for this one structure: SHORT_PUT on the scan
# side (`services/options_svc/compute._INCOME_STRUCTURES`) and NAKED_PUT on the
# Calculator / rescue side (`compute._SINGLE_STRATEGIES`). Both name the same
# trade, so both assign. Do not introduce a third — and do not restate the pair
# here either: `shared.structures` is the one home, and a test fails on a new
# copy of it anywhere in options-scanner or services.


def is_cash_secured_put(pos):
    """True for a single-leg short put — no long leg and no call side (PURE)."""
    return (_structures.is_short_put(pos.get("strategy"))
            and pos.get("short_strike") is not None
            and pos.get("long_strike") is None
            and pos.get("call_short") is None
            and pos.get("call_long") is None)


def is_assignment(pos, settlement):
    """True when this position settles into shares (PURE).

    A cash-secured short put that finished IN the money — settlement STRICTLY
    below the strike, matching `max(strike - spot, 0)`: a put that settles
    exactly at its strike is worth nothing and is abandoned, not exercised.
    """
    if not is_cash_secured_put(pos):
        return False
    try:
        return float(settlement) < float(pos["short_strike"])
    except (TypeError, ValueError):
        return False


def _assign_shares(db_path, pos):
    """Convert an assigned short put into a share lot: cash buys stock AT THE STRIKE.

    ⚠ The reservation is ALREADY back in cash before this runs — `_close` calls
    `paper_account_db.release_buying_power(pos["max_loss_total"])` itself, and for
    a cash-secured put that reservation IS the strike notional. Do NOT add a
    release here to "complete" the sequence: a second one credits the notional to
    cash twice and silently inflates the account, and nothing else about the
    resulting lot looks any different. The single assertion that catches it is
    `reconcile_buying_power(db) == 0.0` — see
    `tests/test_assignment.py::test_assignment_leaves_buying_power_reconciled`.
    The only move left is paying for the shares.

    ⚠ The option keeps its FULL credit, and that is deliberate. `intrinsic_value`
    returns 0 for any strategy outside PCS/CCS/IC, so the settlement above
    realizes `credit - 0`; the assignment's loss is not lost, it lives in the
    share basis (bought at the strike, marked at the settlement price). Giving
    `intrinsic_value` a SHORT_PUT branch would book that loss a SECOND time
    against a lot that already carries it.
    """
    qty = int(pos["quantity"] or 0)
    strike = float(pos["short_strike"])
    shares = MULTIPLIER * qty
    cost = round(strike * shares, 2)
    paper_account_db.debit_cash(db_path, cost)
    paper_account_db.insert_equity_lot(db_path, {
        "symbol": pos["symbol"], "shares": shares, "cost_basis": strike,
        "source": "assignment", "source_position_id": pos["position_id"]})
    log.info("%s ASSIGNED %s %s shares @ %.2f (cost %.2f)", _default_broker.PREFIX,
             pos["symbol"], shares, strike, cost)


# ── Called away ────────────────────────────────────────────────────────────
# The disposal half of the wheel, and the exact mirror of assignment above: a
# covered call that finishes IN the money hands the shares over at the strike.
#
# ⚠ ONE spelling, unlike the short put. The covered call is written by exactly
# one producer (``options_svc.compute.open_income_position``, from the Income
# board's ``COVERED_CALL`` row type) and read by exactly one screen
# (``webgui/pages/options/shares.COVERED_CALL_STRATEGIES``). A second spelling
# here would be a NEW divergence rather than an inherited one — the SHORT_PUT /
# NAKED_PUT pair exists only because two producers were built before either knew
# about the other. The name itself lives in ``shared.structures``;
# ``shared/tests/test_cross_tier_mirrors.py`` pins the Tier-1 page, which cannot
# import it, against that one home.


def is_covered_call(pos):
    """True for a single-leg short call written against held shares (PURE).

    Tested BOTH by strategy and by structure, for the same reason
    ``is_cash_secured_put`` is: structure alone ("one call strike, no long call,
    no put side") equally describes a NAKED short call, which is undefined-risk
    and owns no shares to deliver — calling one away would close a lot that was
    never pledged to it and credit the account for stock it does not hold.
    """
    return (_structures.is_covered_call(pos.get("strategy"))
            and covered_call_strike(pos) is not None
            and pos.get("long_strike") is None
            and pos.get("call_long") is None)


def covered_call_strike(pos):
    """The short call's strike, or None (PURE).

    ``call_short`` FIRST: this schema stores a call structure's strike in
    ``short_strike`` too, but a row naming the call side explicitly is the one to
    believe — the same precedence ``webgui/pages/options/shares.covering_text``
    reads these rows with, and reversing it here would price a disposal off the
    other field on a row that carries both.
    """
    for field in ("call_short", "short_strike"):
        try:
            v = pos.get(field)
            if v is not None:
                return float(v)
        except (TypeError, ValueError):
            continue
    return None


def is_called_away(pos, settlement):
    """True when this position delivers its shares at expiry (PURE).

    A covered call that finished IN the money — settlement STRICTLY above the
    strike, matching ``max(spot - strike, 0)``. A call settling exactly AT its
    strike is worth nothing and is abandoned, so the shares stay. The mirror of
    ``is_assignment``'s strict ``<``, and wrong in the same expensive way if
    relaxed to ``>=``: it would sell stock to satisfy a contract that expired
    worthless.
    """
    if not is_covered_call(pos):
        return False
    strike = covered_call_strike(pos)
    try:
        return strike is not None and float(settlement) > strike
    except (TypeError, ValueError):
        return False


def lot_for_call_away(lots, symbol, shares):
    """The open lot a called-away covered call delivers, or None (PURE).

    The one lot on ``symbol`` holding EXACTLY ``shares``, oldest first.
    ``paper_account_db.close_equity_lot`` disposes of a lot WHOLE — multi-lot
    cost-basis accounting is deliberately not built (see its docstring and the
    2026-09-05 income-window design) — so an inexact match is not a lot this can
    close. ``open_income_position`` enforces the same equality at OPEN time, so
    the exact lot is there by construction; this returns None rather than
    guessing when it is not, and the caller leaves the lot alone and says so.
    """
    want = str(symbol or "").strip().upper()
    for lot in lots or []:
        lot = lot or {}
        if str(lot.get("symbol") or "").strip().upper() != want:
            continue
        try:
            if int(lot.get("shares") or 0) == int(shares):
                return lot
        except (TypeError, ValueError):
            continue
    return None


def _call_away_shares(db_path, pos):
    """Deliver an ITM covered call's shares: the lot is sold AT THE STRIKE.

    ⚠ The cash moves in TWO pieces and only their SUM is ``strike x shares``.
    ``credit_cash`` returns the lot's COST (``cost_basis x shares``) — the mirror
    of the ``debit_cash`` that bought it — and ``realize_pnl`` carries the gain,
    because ``realize_pnl`` moves cash as well as booking P&L. Crediting the full
    ``strike x shares`` here and THEN booking the lot's P&L would credit the gain
    twice; the lot, the exit price and the share count would all still read
    correctly and only the balance would be wrong. The assertion that catches it
    is ``cash + reserved + equity_at_cost == start + realized_pnl`` — see
    ``tests/test_called_away.py::test_the_full_wheel_turns``.

    ⚠ ``_close`` has ALREADY run ``release_buying_power(max_loss_total)``. A
    covered call reserves nothing (the shares are the collateral), so it stores
    ``max_loss_total = 0.0`` and that call is a no-op. Do not "complete" the
    sequence with a release here — and do not store a notional in
    ``max_loss_total`` either, which would credit cash that was never taken.
    """
    qty = int(pos["quantity"] or 0)
    shares = MULTIPLIER * qty
    strike = covered_call_strike(pos)
    lot = lot_for_call_away(paper_account_db.fetch_open_lots(db_path),
                            pos["symbol"], shares)
    if lot is None or strike is None:
        # Nothing to deliver against. The option is already settled (the credit
        # is kept), so the account is coherent — it is the SHARES that would be
        # wrong if we guessed a lot, which is why this says so and stops.
        log.warning("%s CALLED AWAY %s: no open lot of exactly %s shares — the "
                    "option settled but no lot was disposed", _default_broker.PREFIX,
                    pos["symbol"], shares)
        return
    basis = float(lot["cost_basis"])
    realized = paper_account_db.close_equity_lot(
        db_path, lot_id=lot["lot_id"], exit_price=strike, reason="called_away")
    paper_account_db.credit_cash(db_path, round(basis * shares, 2))
    paper_account_db.realize_pnl(db_path, realized)
    log.info("%s CALLED AWAY %s %s shares @ %.2f (basis %.2f, pnl %.2f)",
             _default_broker.PREFIX, pos["symbol"], shares, strike, basis, realized)


# Options settle on the expiration date at the close: 4pm ET = 15:00 CT on a
# regular day, 1pm ET = 12:00 CT on a half day ([early_close] in
# config/sessions.toml), which is ``market_calendar.session_close_on``. Only
# auto-settle a position at/after that instant on its expiry day (never intraday
# at the open — a 0-DTE credit spread must be held to the close), or on any
# later day (recovery for a position whose settlement window was missed).


def should_settle(expiration, today, now_ct):
    """True when an option position should be expiration-settled.

    ``expiration``/``today`` are ISO date strings; ``now_ct`` is a CT datetime
    (naive is read as CT) for the intraday gate. Settles when the expiration is
    in the past (``exp < today`` — recovery for a missed window) OR it is the
    expiry day and the clock is at/after that day's close
    (``session_close_on``: 15:00 CT, or the early close on a half day). A
    malformed/missing date never settles."""
    try:
        exp = date.fromisoformat(str(expiration)[:10])
        tod = date.fromisoformat(str(today)[:10])
    except (ValueError, TypeError):
        return False
    if exp < tod:
        return True
    if exp == tod:
        now = now_ct if now_ct.tzinfo is not None else now_ct.replace(tzinfo=_mc.CT)
        return now >= _mc.session_close_on(exp)
    return False


def excursion_update(prior_mae, prior_mfe, pnl):
    """Roll the running max-adverse / max-favorable excursion for a position (PURE).

    ``pnl`` is the current POSITION-LEVEL unrealized P&L ($). MAE = the most-NEGATIVE
    P&L ever seen (worst drawdown), MFE = the most-POSITIVE (best paper profit). A
    ``None`` prior (first mark) seeds both to ``pnl``. Returns ``(mae, mfe)``, rounded.
    Used to judge — from the book's own history — whether profit targets leave money on
    the table (low MFE-capture) or stops fire too early/late (deep MAE on winners).
    """
    mae = pnl if prior_mae is None else min(prior_mae, pnl)
    mfe = pnl if prior_mfe is None else max(prior_mfe, pnl)
    return round(mae, 2), round(mfe, 2)


def underlying_last(client, symbol):
    """Best-effort last underlying price for settlement, or None.

    Used when the repricer can't supply ``current_underlying`` (it returns None
    for a past expiration, since it skips the doomed chain fetch). Maps a plain index (SPX→$SPX)
    and reads lastPrice/mark/closePrice from a direct quote. Never raises."""
    if client is None or not symbol:
        return None
    api = _schwab_symbol(symbol)
    try:
        r = client.get_quotes([api])
        data = r.json() if hasattr(r, "json") else (r or {})
        info = data.get(api) or data.get(symbol) or {}
        q = info.get("quote", info.get("reference", info)) if isinstance(info, dict) else {}
        px = q.get("lastPrice") or q.get("mark") or q.get("closePrice")
        return float(px) if px else None
    except Exception:
        return None


def _usable_price(value):
    """``value`` as a finite float above zero, else None."""
    try:
        px = float(value)
    except (TypeError, ValueError):
        return None
    return px if math.isfinite(px) and px > 0 else None


def close_on_date(candles, day):
    """The close of the daily candle for session ``day`` (YYYY-MM-DD), or None (PURE).

    Schwab stamps a daily candle at midnight CENTRAL of its session, so the
    Central date of the stamp IS the session date. Read from the raw epoch-ms
    stamp: ``proxy_client``'s DataFrame helpers return NAIVE UTC, the documented
    trap. A zero, negative or non-finite close is no close.
    """
    want = str(day)[:10]
    for c in candles or ():
        try:
            stamp = datetime.fromtimestamp(int(c["datetime"]) / 1000, TZ)
        except (TypeError, ValueError, KeyError, OverflowError, OSError):
            continue
        if stamp.date().isoformat() == want:
            return _usable_price(c.get("close"))
    return None


def _api_symbol(symbol):
    return _schwab_symbol(symbol)


def daily_close_on(client, symbol, day):
    """``symbol``'s daily close on session ``day``, or None. Never raises.

    Reads the year of daily bars - the same request the scan makes for its
    technicals. A PAST session's bar is final, which is the only case this is
    used for, so the proxy store's still-moving last bar cannot reach it.
    """
    if client is None or not symbol:
        return None
    try:
        r = client.get_price_history_every_day(_api_symbol(symbol))
        if getattr(r, "status_code", 200) != 200:
            return None
        data = r.json() if hasattr(r, "json") else (r or {})
        return close_on_date((data or {}).get("candles"), day)
    except Exception:
        log.warning("daily_close_on %s %s failed", symbol, day, exc_info=True)
        return None


def settlement_last(client, symbol):
    """The regular-session last for an expiry-DAY settlement, or None.

    Schwab's equity quote carries the regular session's own last trade beside
    ``lastPrice``, and after 15:00 CT ``lastPrice`` can already be an after-hours
    print. An index quote has no such block and its ``lastPrice`` IS the close,
    so anything without one falls back to ``underlying_last``. Never raises.
    """
    if client is None or not symbol:
        return None
    api = _api_symbol(symbol)
    try:
        r = client.get_quotes([api])
        data = r.json() if hasattr(r, "json") else (r or {})
        info = data.get(api) or data.get(symbol) or {}
        regular = info.get("regular") if isinstance(info, dict) else None
        px = _usable_price((regular or {}).get("regularMarketLastPrice"))
        if px is not None:
            return px
    except Exception:
        pass
    return underlying_last(client, symbol)


def settlement_underlying(client, symbol, expiration, today, close_fn=None):
    """The underlying price an expired option position settles against, or None.

    THE one rule for every paper book (the Account, the Ledger and the captured
    signals), so they cannot disagree about what an expiry was worth:

    * **expiry day** (the caller has already gated on ``should_settle``, so the
      clock is at or after the 15:00 CT close): the regular-session last from a
      direct quote;
    * **any later day**: the EXPIRATION DATE's daily close - never a live quote.
      A position that expired Friday is worth what Friday's close made it, not
      what Monday's open says. ``close_fn(symbol, day)`` supplies that close;
      it defaults to ``daily_close_on`` through ``client``.

    ``None`` means "no usable price": the caller DEFERS and retries next cycle.
    It never falls back from the dated close to a live quote - that fallback is
    the defect this replaced (audit AC-02: +$98.70 at Friday's close booked as
    -$401.30 on Monday).
    """
    try:
        exp = date.fromisoformat(str(expiration)[:10])
        tod = date.fromisoformat(str(today)[:10])
    except (ValueError, TypeError):
        return None
    if exp >= tod:
        return settlement_last(client, symbol)
    day = exp.isoformat()
    try:
        px = (close_fn(symbol, day) if close_fn is not None
              else daily_close_on(client, symbol, day))
    except Exception:
        log.warning("settlement close lookup failed for %s %s", symbol, day,
                    exc_info=True)
        return None
    return _usable_price(px)


def _settle_position(db_path, pos, settlement):
    """Expiration-settle ONE open position at intrinsic against ``settlement``.

    An ITM cash-secured put becomes stock, and an ITM covered call delivers its
    shares. The two are mutually exclusive by construction (a position cannot
    be both a single-leg short put and a single-leg short call), so the order
    of the two tests carries no meaning - the settlement itself is identical
    for all three outcomes, which is why only the REASON and the share step
    differ. There is deliberately NO second detection path for either: a
    deferred settlement means a lot can appear or close a cycle late, which
    beats two mechanisms that can disagree.
    """
    qty = pos["quantity"]
    net, pnl_per = signal_repricer.intrinsic_value(_trade_view(pos), settlement)
    realized = net_realized_pnl(round(pnl_per * qty, 2), pos, qty, expired=True)
    assigned = is_assignment(pos, settlement)
    called = is_called_away(pos, settlement)
    reason = "ASSIGNED" if assigned else ("CALLED_AWAY" if called else "EXPIRED")
    if not _close(db_path, pos, exit_debit=round(net, 2), exit_order_id=None,
                  realized_pnl=realized, reason=reason, status="EXPIRED"):
        return          # already closed by another writer: no shares move twice
    if assigned:
        _assign_shares(db_path, pos)
    elif called:
        _call_away_shares(db_path, pos)
    log.info("%s %s %s %s x%s @ %.2f pnl %.2f (net of fees)", _default_broker.PREFIX,
             reason, pos["symbol"], pos["strategy"], qty, settlement, realized)


def _settle_if_due(db_path, pos, client, now_date, now_ct, close_fn):
    """Settle ``pos`` when its expiry is due. Returns ``"settled"``,
    ``"deferred"`` (due, but no usable price yet) or ``None`` (not due)."""
    if not should_settle(pos["expiration"], now_date, now_ct):
        return None
    settlement = settlement_underlying(client, pos["symbol"], pos["expiration"],
                                       now_date, close_fn=close_fn)
    if not settlement:
        log.warning("%s EXPIRY DEFERRED %s %s: no settlement price, retry next cycle",
                    _default_broker.PREFIX, pos["symbol"], pos["expiration"])
        return "deferred"
    _settle_position(db_path, pos, settlement)
    return "settled"


@paper_lock.serialized
def run_settle_cycle(client, now_date, db_path=None, now_ct=None, close_fn=None):
    """Expiration-settle every open position whose expiry is due; nothing else.

    The 15:05 CT slot (``[slots.paper_settle]``). The hourly manage cycle's last
    run is 14:00 CT, an hour before any option settles, so without this pass a
    position could never settle on its own expiry day. It deliberately does NOT
    reprice or run an exit rule: after the close an option quote is a stale or
    one-sided market, and a rule must never act on one. Returns the count settled.
    """
    now_ct = now_ct or datetime.now(TZ)
    paper_account_db.roll_session_if_needed(db_path, now_date)
    settled = 0
    for pos in paper_account_db.fetch_open_positions(db_path):
        try:
            if _settle_if_due(db_path, pos, client, now_date, now_ct, close_fn) == "settled":
                settled += 1
        except Exception:
            log.exception("%s settle failed for position %s", _default_broker.PREFIX,
                          pos.get("position_id"))
    return settled


@paper_lock.serialized
def run_manage_cycle(client, now_date, broker=None, db_path=None, now_ct=None,
                     lifecycle=False, be_level_fn=None, close_fn=None):
    """Re-price open positions, apply exit rules (target / CUT / expiration), and
    trip the session drawdown halt. RTH gating is the caller's responsibility.

    Expiration settlement fires only at/after 15:00 CT on the expiry day (or any
    later day) via ``should_settle`` — so a 0-DTE spread is held to the close, not
    force-settled at the open — and falls back to a direct underlying quote when
    the repricer can't supply one (a past expiration). ``now_ct`` defaults to the
    live CT clock; inject it for deterministic tests.

    ``lifecycle`` (default False — today's plain TAKE_PROFIT-at-+50% behavior,
    the manual paper account's default)
    opts THIS call into the captured-style break-even lifecycle: the first time
    a position's pnl reaches +50% of credit it ARMS break-even (persisted via
    ``paper_account_db.set_be_armed``) and HOLDs instead of closing, riding
    toward full credit under a break-even stop; a later give-back through
    ``be_level_fn(pos)`` (or a hard money/time/delta stop) closes it. Mirrors
    ``services/options_svc/compute.run_captured_manage_cycle``'s arming, INCLUDING
    its arm-AFTER-``recommend()`` ordering, so the crossing cycle HOLDs (arm and
    hold) via Rule 5 rather than risking a same-cycle break-even stop on a
    tiny-credit structure. ``be_level_fn`` is an optional ``pos ->
    float`` callable supplying the break-even close floor in dollars (e.g.
    round-trip commissions); ignored when ``lifecycle`` is False, defaults to
    $0.0 when ``lifecycle`` is True but no ``be_level_fn`` is supplied."""
    broker = broker or _default_broker
    now_ct = now_ct or datetime.now(TZ)
    signal_repricer.prune_chain_cache()        # fresh quotes for every fill
    paper_account_db.roll_session_if_needed(db_path, now_date)

    for pos in paper_account_db.fetch_open_positions(db_path):
        trade = _trade_view(pos)
        qty = pos["quantity"]
        dte = _dte_remaining(pos["expiration"], now_date)
        mark = signal_repricer.reprice_swing(trade, client)
        per_contract = mark.get("unrealized_pnl")     # ONE contract
        # ⚠ THIS cycle's peak, not ``pos["mfe"]``. The row was fetched before the
        # mark, so its stored value lags by one cycle — and on the very cycle
        # where a trade peaks and then collapses, that lag is the difference
        # between the ratchet locking 50% of the credit and locking nothing.
        # Gap assessment C2.
        mfe = None

        if per_contract is not None:
            pnl = round(per_contract * qty, 2)                 # position-level unrealized
            mae, mfe = excursion_update(pos.get("mae"), pos.get("mfe"), pnl)
            paper_account_db.update_position_mark(
                db_path, pos["position_id"],
                current_value=mark.get("current_value"),
                unrealized_pnl=pnl,
                current_short_delta=mark.get("current_short_delta"),
                # Net per-position Greeks (gap assessment C4) - computed off the
                # chain this reprice already fetched, so no API cost. None when
                # a leg was unquotable, which keeps that position OUT of the
                # book's sum rather than counting it as flat.
                net_delta=mark.get("net_delta"),
                net_gamma=mark.get("net_gamma"),
                net_theta=mark.get("net_theta"),
                net_vega=mark.get("net_vega"),
                mae=mae, mfe=mfe,
                last_mark_ts=datetime.now(TZ).isoformat())

        # Expiration settlement at intrinsic value vs the underlying — only at/
        # after the 15:00 CT close on the expiry day (or later). WHICH price is
        # ``settlement_underlying``'s rule, shared with the Ledger and the
        # captured signals: the regular-session quote on the day, the expiration
        # date's daily close afterwards. Due but unpriceable defers.
        if _settle_if_due(db_path, pos, client, now_date, now_ct, close_fn) is not None:
            continue

        if per_contract is None:
            continue   # unpriceable this cycle; leave the position open

        # ``strategy`` belongs in the BASE ctx, not just the lifecycle branch: the
        # rule engine resolves EVERY threshold per structure through
        # ``shared.trade_mgmt.structure_rules`` (``[structures.*]`` in
        # config/trade_mgmt.toml). Without it a cash-secured put is
        # indistinguishable from a put credit spread and gets the spread's money,
        # time and delta stops. It cannot change spread behaviour: a spread has no
        # table, and ``_recoverable`` also needs ``spot`` + ``short_strike``, which
        # only the lifecycle branch supplies.
        #
        # ``entry_short_delta`` belongs there for the same reason, and sat in the
        # LIFECYCLE branch alone until 2026-09-11 — where the book that trades
        # could not reach it, since lifecycle is off by default for the manual
        # account. So the delta stop always used
        # the absolute ceiling: too tight for a rich short, far too loose for a
        # cheap one. None still means "not recorded" and keeps that fallback,
        # which is every position opened before the column existed.
        ctx = {"entry_credit": pos["entry_credit"], "unrealized_pnl": per_contract,
               "current_short_delta": mark.get("current_short_delta"),
               "dte_remaining": dte, "strategy": pos.get("strategy"),
               "entry_short_delta": pos.get("entry_short_delta")}
        if lifecycle:
            ctx["lifecycle"] = True
            ctx["be_armed"] = bool(pos.get("be_armed"))
            ctx["be_level"] = be_level_fn(pos) if be_level_fn else 0.0
            ctx["spot"] = mark.get("current_underlying")
            ctx["short_strike"] = pos.get("short_strike")
            ctx["call_short"] = pos.get("call_short")
            # The profit-lock ladder (gap assessment C2). ``_locked_profit_level``
            # has taken both of these since it was written and NOTHING ever passed
            # them, so the ratchet was inert whatever the TOML said.
            #
            # LIFECYCLE ONLY, deliberately: the manual book's toggle defaults
            # off, so the book that trades today does not reach this — flipping that toggle is a separate,
            # measured operator decision (see the design doc's finding 2).
            #
            # A missing peak or a zero credit yields None, and
            # ``_locked_profit_level`` returns 0.0 for a missing peak — so a
            # position with no excursion history keeps exactly today's plain
            # break-even behaviour, which is every position opened before this.
            ctx["trail_ladder"] = signal_recommender.ACTIVE_TRAIL_LADDER
            credit_total = (pos["entry_credit"] or 0) * MULTIPLIER * (qty or 1)
            ctx["peak_pnl_frac"] = (mfe / credit_total
                                    if mfe is not None and credit_total > 0
                                    else None)
        # The profit trail ([protect]; docs/plans/2026-11-15-profit-trail-design.md),
        # in BOTH modes: it protects a winner that has not reached the target, which
        # the plain take-profit never did. ``mfe`` is this cycle's position-level
        # best, so per contract it is divided by the quantity, like ``per_contract``.
        ctx.update(signal_recommender.protect_inputs(
            "account", (mfe / qty if mfe is not None and qty else None), now_ct))
        rec = signal_recommender.recommend(ctx)
        tp_frac = signal_recommender.tp_frac_for(pos.get("strategy"))
        if (lifecycle and not pos.get("be_armed") and per_contract
                >= tp_frac * (pos["entry_credit"] * MULTIPLIER)):
            # Arm break-even AFTER recommend() — mirroring the captured cycle
            # (compute.run_captured_manage_cycle), which arms once the mark shows
            # +50%. The crossing cycle therefore HOLDs via Rule 5 (arm-and-hold);
            # arming it BEFORE recommend() would instead let Rule 3's break-even
            # stop fire the SAME cycle whenever round-trip commissions exceed the
            # +50% threshold (a tiny-credit IC), closing at break-even rather than
            # riding the winner. Rule 3 governs from the next cycle onward.
            paper_account_db.set_be_armed(db_path, pos["position_id"])
        if rec["action"] in ("TAKE_PROFIT", "CUT"):
            order = {"signal_id": pos["signal_id"], "symbol": pos["symbol"],
                     "side": "BUY_TO_CLOSE", "strategy": pos["strategy"],
                     "short_strike": pos["short_strike"], "long_strike": pos["long_strike"],
                     "call_short": pos.get("call_short"), "call_long": pos.get("call_long"),
                     "expiration": pos["expiration"], "quantity": qty,
                     "limit_price": mark.get("current_value"), "legs": []}
            resp = broker.submit_order(order, client)
            oid = _record_order(db_path, order, resp)
            if resp["status"] != "FILLED":
                log.warning("%s CLOSE UNFILLED %s %s status=%s (retry next cycle)",
                            _default_broker.PREFIX, pos["symbol"], pos["strategy"], resp["status"])
                continue
            fill = resp["price"]
            gross = round((pos["entry_credit"] - fill) * MULTIPLIER * qty, 2)
            realized = net_realized_pnl(gross, pos, qty, expired=False)
            if not _close(db_path, pos, exit_debit=fill, exit_order_id=oid,
                          realized_pnl=realized, reason=rec["code"], status="CLOSED"):
                continue
            log.info("%s CLOSED %s %s x%s @ %.2f pnl %.2f net (%s)", _default_broker.PREFIX,
                     pos["symbol"], pos["strategy"], qty, fill, realized, rec["code"])

    # Session drawdown guard — never auto-unhalts mid-session.
    if paper_account_db.should_halt(db_path, paper_account_db.open_unrealized(db_path),
                                    config_paper.MAX_SESSION_DRAWDOWN):
        paper_account_db.set_halted(db_path, True)
        log.warning("%s session drawdown breached -> HALTED", _default_broker.PREFIX)


#############################################
# UI SNAPSHOT
#############################################

def account_snapshot(db_path=None):
    """UI-facing account summary for the Portfolio cards."""
    acct = paper_account_db.get_account(db_path)
    open_positions = paper_account_db.fetch_open_positions(db_path)
    open_unreal = paper_account_db.open_unrealized(db_path)
    return {
        "equity": round(acct["cash"] + acct["buying_power_reserved"] + open_unreal, 2),
        "cash": acct["cash"],
        "buying_power_reserved": acct["buying_power_reserved"],
        "open_unrealized": round(open_unreal, 2),
        "session_pnl": round(acct["session_realized_pnl"] + open_unreal, 2),
        "realized_pnl": acct["realized_pnl"],
        "open_count": len(open_positions),
        "halted": bool(acct["halted"]),
    }
