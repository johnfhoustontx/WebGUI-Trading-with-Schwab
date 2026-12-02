"""
Options service — rescue advisory engine (pure).
Version: 1.0.0

Detection (assess_position_risk), strategic context, candidate generation, and
ranking for tested credit spreads. No I/O — callers pass marks/gex/regime in.
See docs/plans/2026-06-21-rescue-tested-trades-design.md.
"""
from __future__ import annotations
import datetime as _dt
import math

from shared import structures as _structures
from shared import trade_mgmt as _trade_mgmt
# A NaN, an infinity or a bool is no reading and takes the missing-value
# branch; a bare float() read a NaN strike as a CRITICAL range position
# (tests/test_rescue_bad_numbers.py). Numeric text is still read.
from shared.numeric import parsed_finite as _num

# The at-risk escalation map, from config/trade_mgmt.toml.
#
# Four of these (delta_critical, delta_drift, money_tested_mult, dte_urgent) are
# DERIVED from the same [stops] table signal_recommender reads, so this board and
# the auto-close manage cycle cannot disagree about what a tested position is.
# They used to be hand-copied here under a comment asking future editors to
# mirror them - which is a rule you can only break silently.
RESCUE_THRESHOLDS = _trade_mgmt.rescue_thresholds()

_STATES = ["ok", "watch", "tested", "critical"]

# The bridge ``trend_regime.state`` values that put the tape AGAINST each side —
# the five-state classifier's two confirmed directions, i.e. the hard votes in
# ``regime_filter._TREND_STATE_VOTE`` (a test pins the two together). Its other
# two directional states name the side they are NOT: ``lack_of_bearishness`` is a
# resilient tape and ``lack_of_bullishness`` is exhaustion at highs, so matching
# on "bear" / "bull" read each as its opposite. The soft leans add no heat.
REGIME_AGAINST_PUTS = frozenset({"bearish"})
REGIME_AGAINST_CALLS = frozenset({"bullish"})


def _max(*states: str) -> str:
    return _STATES[max(_STATES.index(s) for s in states)]


def _dte(expiration: str, today: _dt.date | None = None) -> int:
    try:
        exp = _dt.date.fromisoformat(str(expiration)[:10])
    except Exception:
        return 999
    today = today or _dt.date.today()
    return (exp - today).days


def is_put_side(position) -> bool:
    """True when the position's risk is to the DOWNSIDE.

    The sets themselves moved to ``shared.structures`` — the one home for the
    taxonomy, reached by ``options-scanner`` too. Seven copies had accumulated
    across the tiers and one of them was wrong (``paper_adjust``'s), which is
    what earned them a single home and a test that fails on the next copy. This
    wrapper survives because every caller here holds a position DICT, not a
    strategy string.
    """
    return _structures.is_put_side(position.get("strategy"))


def assess_position_risk(position, mark, gex=None, regime=None, today=None,
                         earnings_date=None) -> dict:
    """Classify a single open position into ok/watch/tested/critical + 0-100 heat.

    position: paper position dict (short_strike, long_strike, entry_credit,
        quantity, strategy, symbol, expiration). mark: latest reprice
        (current_underlying, current_short_delta, unrealized_pnl). gex/regime are
        optional heat *modifiers* (never standalone triggers).

    ``earnings_date`` (gap assessment B7) is the symbol's next scheduled report,
    INJECTED rather than looked up so this stays a pure decision over a position
    and a mark - the caller owns the SQLite read, exactly as ``sector_of`` is
    injected into the paper engine's concentration caps. It joins gex/regime as a
    **modifier**, deliberately: measured over the 132 closed captured signals
    whose whole life sits inside the earnings calendar's coverage window, the ones
    that spanned a report did BETTER (mean R -0.059 at a 14.9% win rate against
    -0.241 and 12.3%), so the sourced claim is not reproduced in this book and
    must not be allowed to call a calm position tested. (The raw all-time split
    looked damning - +0.254 / 75.6% against -0.032 / 16.2% - but the calendar
    only starts 2026-08-24, so everything earlier was filed as "no report" and the
    comparison was really June-July against August-September.)

    Returns ``earnings_inside`` and ``pinned_at_expiry`` alongside the state, both
    always present so a reader never special-cases a missing key.
    """
    th = RESCUE_THRESHOLDS
    state = "ok"
    heat = 0.0

    short = position.get("short_strike")
    und = mark.get("current_underlying")
    put_side = is_put_side(position)
    dte = mark.get("dte")
    if dte is None:
        dte = _dte(position.get("expiration"), today)

    # 1. proximity to short strike
    if short and und:
        # for a put spread, danger is underlying falling toward/below short
        gap = (und - short) / short if put_side else (short - und) / short
        if gap <= 0:                       # through the short strike
            state = _max(state, "critical"); heat += 45
        elif gap <= th["proximity_tested_pct"]:
            state = _max(state, "tested"); heat += 32
        elif gap <= th["proximity_watch_pct"]:
            state = _max(state, "watch"); heat += 18

    # 2. short delta
    d = abs(mark.get("current_short_delta") or 0.0)
    if d >= th["delta_critical"]:
        state = _max(state, "critical"); heat += 25
    elif d >= th["delta_warn"]:
        state = _max(state, "tested"); heat += 15

    # 3. P&L vs credit
    credit_dollars = (position.get("entry_credit") or 0.0) * 100 * (position.get("quantity") or 1)
    pnl = mark.get("unrealized_pnl")
    if credit_dollars > 0 and pnl is not None and pnl < 0:
        mult = abs(pnl) / credit_dollars
        if mult >= th["money_critical_mult"]:
            state = _max(state, "critical"); heat += 20
        elif mult >= th["money_tested_mult"]:
            state = _max(state, "tested"); heat += 14
        elif mult >= th["money_warn_mult"]:
            state = _max(state, "watch"); heat += 8

    # 4. time
    if dte <= th["dte_urgent"] and state != "ok":
        state = _max(state, "critical"); heat += 10
    elif dte <= th["dte_manage"] and state in ("tested", "critical"):
        heat += 6

    # 5. GEX modifier — short strike on the wrong side of the gamma flip
    if gex and short and und:
        flip = gex.get("flip")
        if flip and put_side and und < flip:
            heat += 8            # negative-gamma, vol-expansion danger
        wall = gex.get("put_wall") if put_side else gex.get("call_wall")
        if wall and short and abs(short - wall) / short <= 0.005:
            heat -= 5            # resting on a wall -> bounce more likely

    # 6. regime modifier — strategy fighting the tape. Exact state names, never a
    # substring: see REGIME_AGAINST_PUTS.
    if regime:
        ts = (regime.get("trend_state") or "").lower()
        if put_side and ts in REGIME_AGAINST_PUTS:
            heat += 6
        if (not put_side) and ts in REGIME_AGAINST_CALLS:
            heat += 6

    # 7. earnings modifier — a report lands inside this position's life (B7).
    # Weighted the same as the regime tilt above, which is the honest weight for a
    # factor the sources support and this book's own data does not reproduce. It
    # NEVER touches ``state``: see the docstring.
    earnings_inside = _earnings_inside(position, earnings_date, today)
    if earnings_inside:
        heat += 6

    # 8. expiry-day pin (B5) — a PHYSICALLY-settled short sitting on its strike on
    # expiration day, where an after-hours move can produce an exercise notice.
    # Information, not a second escalation path: rule 1 (proximity) and rule 4
    # (dte_urgent) between them already read critical here. Index options are
    # exempt because they are European and cash-settled — B5's own carve-out.
    pinned = _pinned_at_expiry(position, und, th, today)
    if pinned:
        heat += 6

    heat = max(0.0, min(100.0, heat))
    return {"state": state, "heat": round(heat, 1), "dte": dte,
            "earnings_inside": earnings_inside, "pinned_at_expiry": pinned}


def _as_date(value):
    """An ISO date string as a ``date``, or ``None``. Never raises.

    A malformed date must not raise inside the board's per-position read, and must
    not be allowed to invent a report either.
    """
    if isinstance(value, _dt.date) and not isinstance(value, _dt.datetime):
        return value
    if isinstance(value, _dt.datetime):
        return value.date()
    if not isinstance(value, str):
        return None
    try:
        return _dt.date.fromisoformat(value.strip()[:10])
    except ValueError:
        return None


def _earnings_inside(position, earnings_date, today=None) -> bool:
    """Does a scheduled report fall between today and this position's expiry?

    Inclusive at both ends: a report on expiration morning is the most
    consequential case there is, and ``shared.earnings.days_to_earnings`` makes
    the same choice about a report TODAY. A report already past, or one landing
    after the position is gone, changes nothing about the position.
    """
    report = _as_date(earnings_date)
    expiry = _as_date(position.get("expiration") if isinstance(position, dict) else None)
    if report is None or expiry is None:
        return False
    day = today or _dt.date.today()
    return day <= report <= expiry


def _pinned_at_expiry(position, underlying, thresholds, today=None) -> bool:
    """Is an assignable short sitting on its strike, on expiration day?

    Three conditions, and each is a decision:

    * **expiration day**, not merely near it — ordinary proximity is rule 1's job
      and already escalates. Pin risk is specifically an expiration-day fact.
    * **within the proximity threshold**, reusing ``proximity_tested_pct`` rather
      than a second number so the two cannot drift.
    * **physically settled.** An index option is European and cash-settled, so a
      pin there is a settlement price and not an assignment risk. B5 asks for
      exactly this carve-out.

    No spot, no strike, no expiry -> False. Unknown proximity is not a pin.
    """
    if not isinstance(position, dict):
        return False
    expiry = _as_date(position.get("expiration"))
    if expiry is None or expiry != (today or _dt.date.today()):
        return False
    if _instrument_kind(position.get("symbol", "")) == "index":
        return False
    short = _short_of(position)
    if not short or underlying is None:
        return False
    try:
        return abs(float(underlying) - float(short)) / float(short) <= \
            thresholds["proximity_tested_pct"]
    except (TypeError, ValueError, ZeroDivisionError):
        return False


def _short_of(position):
    """The threatened short strike — ``call_short`` for a call-side structure.

    ``short_strike`` holds the put-side short for PCS/IC and the sold strike for
    both single-leg income structures; a CCS's sold call lives in ``call_short``.
    The taxonomy decides which, never a membership test spelled out here.
    """
    if is_put_side(position):
        return position.get("short_strike")
    return position.get("call_short") or position.get("short_strike")


def _instrument_kind(symbol: str) -> str:
    s = (symbol or "").upper()
    if s.startswith("/"):
        return "futures"
    from services.options_svc.commission import is_index_symbol
    return "index" if is_index_symbol(s) else "equity"


def strategic_context(position, gex=None, regime=None, underlying=None,
                      earnings_date=None, earnings_status=None, today=None) -> dict:
    """Market-structure annotation: dealer gamma, regime, settlement mechanics.
    Returns notes[] + boolean flags used as ranking modifiers (never hard gates).

    ``earnings_date`` / ``earnings_status`` come from ``shared.earnings`` via the
    caller (gap assessment B7). ⚠ The status matters as much as the date:
    ``not_listed`` means the vendor does not carry the symbol — *we do not know* —
    and a board that renders that as "no earnings" walks the reader into an
    unlisted report wearing the appearance of protection, which is the trap
    ``shared.earnings.coverage`` exists to name.
    """
    notes: list[str] = []
    kind = _instrument_kind(position.get("symbol", ""))
    short = position.get("short_strike")
    is_put = is_put_side(position)

    negative_gamma = False
    near_wall = False
    if gex:
        flip = gex.get("flip")
        if flip and underlying is not None:
            if (is_put and underlying < flip) or ((not is_put) and underlying > flip):
                negative_gamma = True
                notes.append(f"Short side is past the gamma flip ({flip:g}) — "
                             f"negative gamma, vol likely to expand; rolling here is risky.")
        wall = gex.get("put_wall") if is_put else gex.get("call_wall")
        if wall and short and abs(short - wall) / short <= 0.01:
            near_wall = True
            notes.append(f"Short strike rests near a {'put' if is_put else 'call'} "
                         f"wall ({wall:g}) — a bounce is statistically more likely.")

    # ⚠ ASSIGNMENT RISK IS MONEYNESS-AWARE (gap assessment B5, defect 13).
    # Until 2026-09-12 the equity branch below set this unconditionally True with
    # a note about ex-dividend and deep-ITM shorts — so the flag was on for every
    # equity short ever assessed and therefore carried no information at all,
    # while the futures branch beside it had gated on moneyness all along.
    assignment_risk = False
    if kind == "index":
        notes.append("Index option (European, cash-settled): no early-assignment risk; "
                     "holding to expiration is structurally safe from assignment.")
    elif kind == "futures":
        deep_itm = short and underlying is not None and (
            (is_put and underlying < short) or ((not is_put) and underlying > short))
        assignment_risk = bool(deep_itm)
        if deep_itm:
            notes.append("Futures option (American): short is ITM — early assignment / "
                         "futures-contract delivery is possible.")
        else:
            notes.append("Futures option (American): assignment possible if the short goes ITM.")
    else:
        # ⚠ No spot -> stay conservative and keep the flag. Unknown moneyness must
        # not CLEAR a risk; absent a price the honest statement is the general one.
        if underlying is None or not short:
            assignment_risk = True
            notes.append("Equity/ETF option (American): early assignment is possible, "
                         "and there is no live price to say how close the short is.")
        else:
            itm = (underlying < short) if is_put else (underlying > short)
            assignment_risk = bool(itm)
            if itm:
                notes.append("Equity/ETF option (American): the short is in the money — "
                             "early assignment is possible.")
            else:
                notes.append("Equity/ETF option (American): the short is out of the "
                             "money; assignment becomes possible if it goes ITM.")
        # ⚠ The old note also promised an ex-dividend check. There is no
        # ex-dividend DATE anywhere in this repo — the chain carries
        # ``dividendYield`` and nothing else — so it described a test that does not
        # exist. Naming an untested risk is the failure mode this audit keeps
        # finding, so the claim is gone rather than restated.

    pinned = _pinned_at_expiry(position, underlying, RESCUE_THRESHOLDS, today)
    if pinned:
        notes.append("Expiration day with the short on its strike: settlement can land "
                     "either side, and an assignment here is decided after the close.")

    earnings_inside = _earnings_inside(position, earnings_date, today)
    if earnings_inside:
        notes.append(f"An earnings report ({_as_date(earnings_date)}) lands before this "
                     f"position expires — the move can exceed the expected one.")
    elif earnings_status == "not_listed":
        notes.append("Earnings: not checked — the calendar does not carry this symbol, "
                     "so a report before expiry cannot be ruled out.")

    if regime:
        ts = (regime.get("trend_state") or "")
        if ts:
            notes.append(f"Regime: {ts} (confidence {regime.get('trend_confidence', 0):.0%}).")

    return {"notes": notes, "negative_gamma": negative_gamma,
            "near_wall": near_wall, "assignment_risk": assignment_risk, "kind": kind,
            "earnings_inside": earnings_inside, "pinned_at_expiry": pinned}


_ROLL_ACTIONS = {"roll_down", "roll_out", "roll_down_out", "inverted"}


def score_candidate(candidate, old_max_loss, old_short_delta, ctx) -> float:
    """0-100 desirability. Priority: max-loss reduction per net $ spent, delta
    flattening, credit-vs-debit, GEX/regime fit, breakeven. Pure."""
    c = candidate if isinstance(candidate, dict) else candidate.model_dump()
    score = 50.0

    # 1. max-loss reduction (per net dollar spent when it costs money)
    new_ml = c.get("new_max_loss")
    if new_ml is not None and old_max_loss:
        reduction = (old_max_loss - new_ml) / old_max_loss   # fraction
        score += 30 * max(-1.0, min(1.0, reduction))
        spent = max(0.0, -c.get("net_cash", 0.0)) + abs(c.get("commission", 0.0))
        if spent > 0 and old_max_loss - new_ml > 0:
            efficiency = (old_max_loss - new_ml) / spent
            score += min(10.0, efficiency / 5.0)

    # 2. delta flattening
    nd = c.get("new_short_delta")
    if nd is not None and old_short_delta:
        score += 15 * max(-1.0, min(1.0, (abs(old_short_delta) - abs(nd)) / abs(old_short_delta)))

    # 3. credit vs debit (net of commission)
    net = c.get("net_cash", 0.0)
    score += 8 if net >= 0 else -12   # never roll for a debit just to save it

    # 4. GEX/regime fit
    if c.get("action") in _ROLL_ACTIONS and ctx.get("negative_gamma"):
        score -= 12
    if c.get("action") in _ROLL_ACTIONS and ctx.get("near_wall"):
        score += 6

    # 5. breakeven improvement handled via max_loss/delta; small tilt for closes
    if c.get("action") == "close":
        score += 2   # capital preservation is always available

    return round(max(0.0, min(100.0, score)), 1)


#############################################
# CANDIDATE BUILDERS (pure)
#############################################
#
# Each builder is build_<action>(position, mark, price_leg, ctx) -> dict | None.
# Returns a uniform candidate dict (shaped like RescueCandidate) or None when the
# action is not applicable / cannot be priced. Never raises — returns None on
# missing data / None prices; the orchestrator wraps calls in try/except.
#
# price_leg(symbol, expiry, right, strike) -> per-contract mid for ONE option leg
# (right is "PUT"|"CALL"), or None if unpriceable.

from services.options_svc.commission import commission_for, futures_commission  # noqa: E402


def _spread_max_loss_dollars(width, qty, total_credit_dollars) -> float:
    """Defined-risk spread max loss in dollars: width*100*qty - the credit the
    spread itself was sold for.

    ⚠ ``total_credit_dollars`` is the credit carried by the position that
    REMAINS, never "the original credit plus the action's net cash". A roll or
    a narrow realizes its cash at once; counting that again here reserved the
    realized loss a second time ($1,060 against $760 on a 10-wide spread sold
    for 2.40, closed at 5.40 and reopened for 2.40 - audit AC-13)."""
    return _structures.credit_spread_max_loss(width, qty, total_credit_dollars)


def _add_days(expiry, n) -> str:
    try:
        d = _dt.date.fromisoformat(str(expiry)[:10])
        return (d + _dt.timedelta(days=n)).isoformat()
    except Exception:
        return expiry


def _roll_expiry(price_leg, symbol, expiry, days=None) -> tuple:
    """``(new_expiry, days_added)`` for a roll out: the LISTED expiry nearest
    ``[rescue] roll_out_days`` past ``expiry``, strictly after it, a tie going
    to the later one (more time is what a roll out buys).

    The list comes from the pricer's ``listed_expiries(symbol)`` when it has one
    (``compute._make_leg_pricer`` does). Without a list - a pricer that has none,
    or a listing that failed - the calendar date is kept, as it always was.

    Until 2026-11-28 every roll out reopened at expiry + 30 calendar days. A
    Friday expiry + 30 is a Sunday: the chain for that date is empty, the new
    legs priced None, and the candidate silently left the menu.
    """
    if days is None:
        days = _trade_mgmt.rescue_roll_out_days()
    target = _add_days(expiry, days)
    listed = getattr(price_leg, "listed_expiries", None)
    try:
        start = _dt.date.fromisoformat(str(expiry)[:10])
        goal = _dt.date.fromisoformat(target)
        dates = []
        for raw in (listed(symbol) if callable(listed) else None) or []:
            try:
                d = _dt.date.fromisoformat(str(raw)[:10])
            except ValueError:
                continue
            if d > start:
                dates.append(d)
    except Exception:
        return target, days
    if not dates:
        return target, days
    best = min(dates, key=lambda d: (abs((d - goal).days), -d.toordinal()))
    return best.isoformat(), (best - start).days


def _roll_expiries(price_leg, symbol, expiry) -> list:
    """``[(new_expiry, days_added)]`` for every roll-out target
    (``[rescue] roll_out_days`` first, then ``roll_out_more_days``), each on
    its nearest listed expiry. Two targets that land on one date are one."""
    out = []
    for days in _trade_mgmt.rescue_choices()["roll_days"]:
        found = _roll_expiry(price_leg, symbol, expiry, days)
        if found[0] not in [e for e, _ in out]:
            out.append(found)
    return out


def _leg(side, right, strike, expiry, qty, price):
    # ⚠ est_fill_legs prices are LOAD-BEARING, not display-only (that claim was
    # corrected 2026-08-20): paper_adjust._reprice_candidate_net reprices these
    # legs for the stale-price guard, and apply_roll's _pair_debit books the
    # close from them. Builders must therefore never hand this helper a None for
    # a leg the apply path reads — roll close pairs go through _close_pair, which
    # substitutes the mark's cv-split instead. The 0.0 coalesce remains only as
    # the last-resort contract guard (RescueLeg.price is a non-Optional float;
    # a None would raise a pydantic ValidationError and sink the WHOLE advisory).
    return {"side": side, "right": right, "strike": strike, "expiry": expiry,
            "qty": qty, "price": float(price) if price is not None else 0.0}


def _close_legs(position) -> int:
    """Option legs it takes to CLOSE this position.

    A vertical is two (buy back the short, sell the long); an IRON CONDOR is
    four, because it is a put spread AND a call spread. `commission_for(2, ...)`
    was charged unconditionally until 2026-08-20, understating every IC close by
    $0.65 x 2 x qty and making the close look cheaper than it is against the
    adjustment alternatives it is ranked against.

    The Income Window's structures are ONE leg. They reached this function only
    once they could be marked (2026-09-11) - before that ``build_close`` returned
    None for them - so the two-leg default was never actually charged, and it
    would have overstated every such close by $0.65 a contract.
    """
    return _structures.option_legs(position.get("strategy"))


def _close_pair(position, mark, price_leg, right):
    """The two legs that CLOSE the current spread — [BUY old_short, SELL old_long]
    at the current expiry — priced live, else split from the mark's ``cv``.

    Every roll candidate carries these AHEAD of its reopen pair, so (a) the
    stale-price guard reprices the same legs the stored ``net_cash`` was built
    from (it used to see only the reopen pair, making even unchanged quotes read
    as drift equal to the whole close debit — no roll_out could ever be applied),
    and (b) ``apply_roll`` books a REAL exit debit instead of the entry-credit
    scratch fallback that overstated equity by ``(cv − entry_credit)·100·qty``.

    When either old leg is unpriceable, BOTH carry the cv-split — the BUY-back at
    ``cv``, the sell at 0.0 — so the pair debit is exactly the ``cv`` the
    economics used. Never the old 0.0/0.0 coalesce, which ``_pair_debit`` read as
    a real zero-cost close (fixed 2026-08-20).
    """
    qty = position.get("quantity") or 1
    sym = position["symbol"]
    expiry = position["expiration"]
    os_px = price_leg(sym, expiry, right, position["short_strike"])
    ol_px = price_leg(sym, expiry, right, position["long_strike"])
    if os_px is None or ol_px is None:
        os_px, ol_px = mark.get("current_value") or 0.0, 0.0
    return [_leg("BUY", right, position["short_strike"], expiry, qty, os_px),
            _leg("SELL", right, position["long_strike"], expiry, qty, ol_px)]


def build_close(position, mark, price_leg, ctx) -> dict | None:
    qty = position.get("quantity") or 1
    sym = position["symbol"]
    cv = mark.get("current_value")
    if cv is None:
        return None
    gross = -round(cv * 100 * qty, 2)
    commission = commission_for(_close_legs(position), sym, qty)
    return {
        "action": "close",
        "label": "Close now (systematic stop)",
        "apply_kind": "execute",
        "gross_cash": gross,
        "commission": commission,
        "net_cash": round(gross - commission, 2),
        "realized_pnl": mark.get("unrealized_pnl"),
        "new_max_loss": 0.0,
        "new_short_delta": 0.0,
        "new_width": None,
        "new_expiry": None,
        "dte_after": mark.get("dte"),
        "est_fill_legs": [],
        "rationale": ["Locks the current loss, removes all further risk."],
        "warnings": [],
    }


def build_partial_close(position, mark, price_leg, ctx) -> dict | None:
    qty = position.get("quantity") or 1
    if qty <= 1:
        return None
    sym = position["symbol"]
    cv = mark.get("current_value")
    if cv is None:
        return None
    cur_delta = mark.get("current_short_delta")
    w = position.get("width") or abs(position["short_strike"] - position["long_strike"])
    old_ml = position.get("max_loss_total") or w * 100 * qty
    close_qty = qty // 2
    remaining = qty - close_qty
    gross = -round(cv * 100 * close_qty, 2)
    commission = commission_for(_close_legs(position), sym, close_qty)
    new_max_loss = round(old_ml * remaining / qty, 2)
    # realized P&L locked in on the CLOSED fraction only.
    _pnl = mark.get("unrealized_pnl")
    realized = round(_pnl * close_qty / qty, 2) if _pnl is not None else None
    return {
        "action": "partial_close",
        "label": f"Close {close_qty} of {qty} contracts (scale down)",
        "apply_kind": "execute",
        "gross_cash": gross,
        "commission": commission,
        "net_cash": round(gross - commission, 2),
        "realized_pnl": realized,
        "new_max_loss": new_max_loss,
        "new_short_delta": cur_delta,
        "new_width": None,
        "new_expiry": None,
        "dte_after": mark.get("dte"),
        "est_fill_legs": [],
        "rationale": [f"Sheds {close_qty}/{qty} of the position; "
                      f"max loss falls to ${new_max_loss:.0f}."],
        "warnings": [],
    }


def build_narrow(position, mark, price_leg, ctx) -> dict | None:
    strategy = position.get("strategy")
    if strategy not in ("PCS", "CCS"):
        return None
    qty = position.get("quantity") or 1
    sym = position["symbol"]
    expiry = position["expiration"]
    w = position.get("width") or abs(position["short_strike"] - position["long_strike"])
    if w <= 1:
        return None
    cur_delta = mark.get("current_short_delta")
    entry_credit_d = (position.get("entry_credit") or 0) * 100 * qty
    old_long = position["long_strike"]
    if strategy == "PCS":
        right = "PUT"
        new_long = position["short_strike"] - round(w / 2)
    else:  # CCS
        right = "CALL"
        new_long = position["short_strike"] + round(w / 2)
    p_old = price_leg(sym, expiry, right, old_long)
    p_new = price_leg(sym, expiry, right, new_long)
    if p_old is None or p_new is None:
        return None
    gross = round((p_old - p_new) * 100 * qty, 2)   # sell old long(+), buy closer long(-)
    commission = commission_for(2, sym, qty)
    new_width = abs(position["short_strike"] - new_long)
    # The narrowing debit is realized at once; the spread that remains carries
    # its original credit over a smaller width.
    new_max_loss = _spread_max_loss_dollars(new_width, qty, entry_credit_d)
    return {
        "action": "narrow",
        "label": "Narrow the spread",
        "apply_kind": "execute",
        "gross_cash": gross,
        "commission": commission,
        "net_cash": round(gross - commission, 2),
        "new_max_loss": new_max_loss,
        "new_short_delta": cur_delta,
        "new_width": new_width,
        "new_expiry": expiry,
        "dte_after": mark.get("dte"),
        "est_fill_legs": [
            _leg("SELL", right, old_long, expiry, qty, p_old),
            _leg("BUY", right, new_long, expiry, qty, p_new),
        ],
        "rationale": [f"Width {w:g}->{new_width:g}; locks a small loss but caps "
                      f"catastrophic loss at ${new_max_loss:.0f}."],
        "warnings": [],
    }


def _sold_spread_strikes(price_leg, expiry, right, target, width, beyond=None,
                         any_width=False):
    """``(short, long)`` of a credit spread to SELL: the listed short strike
    nearest ``target`` that is past ``beyond`` (above it for a call, below for
    a put; None for no such limit) and has a listed strike ``width`` further
    out. Without a list - a pricer that has none, or a chain that failed -
    ``target`` itself.

    The list comes from the pricer's ``chain_for`` (``compute._make_leg_pricer``).
    A strike worked out by arithmetic is often not listed (a 433 between a 432.5
    and a 435), and the conversion then silently left the menu.

    ``any_width``: the width is only a guide (a single option's spread, sized
    off its strike), so the far strike is the listed one nearest it."""
    sign = 1 if right == "CALL" else -1
    strikes = set()
    chain_for = getattr(price_leg, "chain_for", None)
    try:
        chain = chain_for(expiry) if callable(chain_for) else None
        key = "callExpDateMap" if right == "CALL" else "putExpDateMap"
        for by_strike in ((chain or {}).get(key) or {}).values():
            strikes.update(float(k) for k in by_strike or {})
    except Exception:
        strikes = set()
    if any_width and strikes:
        near = [s for s in strikes if beyond is None or sign * (s - beyond) > 1e-9]
        near = [s for s in near if any(sign * (f - s) > 1e-9 for f in strikes)]
        if near:
            short = min(near, key=lambda s: (abs(s - target), -sign * s))
            far = min((f for f in strikes if sign * (f - short) > 1e-9),
                      key=lambda f: (abs(f - (short + sign * width)), sign * f))
            return short, far
    ok = [s for s in strikes
          if (beyond is None or sign * (s - beyond) > 1e-9)
          and round(s + sign * width, 4) in strikes]
    short = min(ok, key=lambda s: (abs(s - target), -sign * s)) if ok else target
    return short, short + sign * width


def build_convert_ic(position, mark, price_leg, ctx) -> dict | None:
    strategy = position.get("strategy")
    if strategy not in ("PCS", "CCS"):
        return None
    qty = position.get("quantity") or 1
    sym = position["symbol"]
    expiry = position["expiration"]
    w = position.get("width") or abs(position["short_strike"] - position["long_strike"])
    und = mark.get("current_underlying")
    old_ml = position.get("max_loss_total") or w * 100 * qty
    cur_delta = mark.get("current_short_delta")
    short = position["short_strike"]
    base = und if und is not None else short
    # PCS: a call spread above. CCS: a put spread below.
    right, sign = ("CALL", 1) if strategy == "PCS" else ("PUT", -1)
    target = round(base + sign * max(abs(base - short), base * 0.01))
    # Price already past the short strike mirrors back ONTO the short strike,
    # which is the butterfly under the condor's name: keep a gap between them.
    if sign * (target - short) <= 0:
        target = short + sign * w * _trade_mgmt.rescue_verdict()["condor_gap_widths"]
    s1, l1 = _sold_spread_strikes(price_leg, expiry, right, target, w, short)
    ps = price_leg(sym, expiry, right, s1)
    pl = price_leg(sym, expiry, right, l1)
    if ps is None or pl is None:
        return None
    credit_pc = max(0.0, ps - pl)
    gross = round(credit_pc * 100 * qty, 2)
    commission = commission_for(2, sym, qty)
    new_max_loss = round(max(0.0, old_ml - gross), 2)
    return {
        "action": "convert_ic",
        "label": "Convert to Iron Condor",
        "apply_kind": "execute",
        "gross_cash": gross,
        "commission": commission,
        "net_cash": round(gross - commission, 2),
        "new_max_loss": new_max_loss,
        "new_short_delta": cur_delta,
        "new_width": w,
        "new_expiry": expiry,
        "dte_after": mark.get("dte"),
        "est_fill_legs": [
            _leg("SELL", right, s1, expiry, qty, ps),
            _leg("BUY", right, l1, expiry, qty, pl),
        ],
        "rationale": [f"Collects ${gross:.0f} credit on the untested side, cuts max "
                      f"loss to ${new_max_loss:.0f}, flattens delta."],
        "warnings": ["Caps the upside / adds opposite-side risk on a sharp reversal."],
    }


def build_convert_butterfly(position, mark, price_leg, ctx) -> dict | None:
    strategy = position.get("strategy")
    if strategy not in ("PCS", "CCS"):
        return None
    qty = position.get("quantity") or 1
    sym = position["symbol"]
    expiry = position["expiration"]
    w = position.get("width") or abs(position["short_strike"] - position["long_strike"])
    old_ml = position.get("max_loss_total") or w * 100 * qty
    cur_delta = mark.get("current_short_delta")
    short = position["short_strike"]
    if strategy == "PCS":
        right, s1, l1 = "CALL", short, short + w
    else:  # CCS
        right, s1, l1 = "PUT", short, short - w
    ps = price_leg(sym, expiry, right, s1)
    pl = price_leg(sym, expiry, right, l1)
    if ps is None or pl is None:
        return None
    credit_pc = max(0.0, ps - pl)
    gross = round(credit_pc * 100 * qty, 2)
    commission = commission_for(2, sym, qty)
    new_max_loss = round(max(0.0, old_ml - gross), 2)
    return {
        "action": "convert_butterfly",
        "label": "Convert to Iron Butterfly",
        "apply_kind": "execute",
        "gross_cash": gross,
        "commission": commission,
        "net_cash": round(gross - commission, 2),
        "new_max_loss": new_max_loss,
        "new_short_delta": cur_delta,
        "new_width": w,
        "new_expiry": expiry,
        "dte_after": mark.get("dte"),
        "est_fill_legs": [
            _leg("SELL", right, s1, expiry, qty, ps),
            _leg("BUY", right, l1, expiry, qty, pl),
        ],
        "rationale": [f"Richer ATM credit (${gross:.0f}); tighter profit zone "
                      f"centered near {s1:g}."],
        "warnings": [f"Profits only if price pins near {s1:g}."],
    }


def _rolled_away(position, price_leg, expiry, w, widths):
    """``(right, new_short, new_long)``: a credit spread moved ``widths``
    widths away from the money (down for puts, up for calls), on listed
    strikes of the same width when the chain lists them."""
    right, sign = ("PUT", -1) if position.get("strategy") == "PCS" else ("CALL", 1)
    short = position["short_strike"]
    new_short, new_long = _sold_spread_strikes(
        price_leg, expiry, right, short + sign * widths * w, w, short)
    return right, new_short, new_long


def build_roll_down(position, mark, price_leg, ctx, widths=1) -> dict | None:
    strategy = position.get("strategy")
    if strategy not in ("PCS", "CCS"):
        return None
    qty = position.get("quantity") or 1
    sym = position["symbol"]
    expiry = position["expiration"]
    w = position.get("width") or abs(position["short_strike"] - position["long_strike"])
    cv = mark.get("current_value")
    if cv is None:
        return None
    right, new_short, new_long = _rolled_away(position, price_leg, expiry, w, widths)
    ns = price_leg(sym, expiry, right, new_short)
    nl = price_leg(sym, expiry, right, new_long)
    if ns is None or nl is None:
        return None
    credit_new_pc = max(0.0, ns - nl)
    gross = round((-cv + credit_new_pc) * 100 * qty, 2)
    commission = commission_for(4, sym, qty)
    # The new spread's own risk: its width less the credit IT was sold for.
    # The loss on the spread being closed is realized by the roll itself.
    new_max_loss = _spread_max_loss_dollars(w, qty, credit_new_pc * 100 * qty)
    way = "down" if right == "PUT" else "up"
    return {
        "action": "roll_down",
        "label": (f"Roll {way} (same expiry)" if widths == 1
                  else f"Roll {way} {widths:g} widths (same expiry)"),
        "apply_kind": "execute",
        "gross_cash": gross,
        "commission": commission,
        "net_cash": round(gross - commission, 2),
        "new_max_loss": new_max_loss,
        "new_short_delta": None,
        "new_width": w,
        "new_expiry": expiry,
        "dte_after": mark.get("dte"),
        "est_fill_legs": _close_pair(position, mark, price_leg, right) + [
            _leg("SELL", right, new_short, expiry, qty, ns),
            _leg("BUY", right, new_long, expiry, qty, nl),
        ],
        "rationale": [f"Closes the tested spread (-${cv * 100 * qty:.0f}) and reopens "
                      f"at {new_short:g}/{new_long:g} for ${credit_new_pc * 100 * qty:.0f}; "
                      f"net ${gross:.0f}."],
        "warnings": [],
    }


def build_roll_out(position, mark, price_leg, ctx, target=None) -> dict | None:
    """Same strikes, a later expiry. ``target`` is ``(new_expiry, days_added)``;
    None takes ``[rescue] roll_out_days``."""
    strategy = position.get("strategy")
    if strategy not in ("PCS", "CCS", "IC"):
        return None
    qty = position.get("quantity") or 1
    sym = position["symbol"]
    expiry = position["expiration"]
    new_expiry, added = target or _roll_expiry(price_leg, sym, expiry)
    if strategy == "IC":
        return _ic_roll_out(position, mark, price_leg, new_expiry, added)
    w = position.get("width") or abs(position["short_strike"] - position["long_strike"])
    cv = mark.get("current_value")
    if cv is None:
        return None
    cur_delta = mark.get("current_short_delta")
    is_put = is_put_side(position)
    right = "PUT" if is_put else "CALL"
    ns = price_leg(sym, new_expiry, right, position["short_strike"])
    nl = price_leg(sym, new_expiry, right, position["long_strike"])
    if ns is None or nl is None:
        return None
    credit_new_pc = max(0.0, ns - nl)
    gross = round((-cv + credit_new_pc) * 100 * qty, 2)
    commission = commission_for(4, sym, qty)
    # The new spread's own risk: its width less the credit IT was sold for.
    # The loss on the spread being closed is realized by the roll itself.
    new_max_loss = _spread_max_loss_dollars(w, qty, credit_new_pc * 100 * qty)
    return {
        "action": "roll_out",
        "label": "Roll out (more time)",
        "apply_kind": "execute",
        "gross_cash": gross,
        "commission": commission,
        "net_cash": round(gross - commission, 2),
        "new_max_loss": new_max_loss,
        "new_short_delta": cur_delta,
        "new_width": w,
        "new_expiry": new_expiry,
        "dte_after": (mark.get("dte") or 0) + added,
        "est_fill_legs": _close_pair(position, mark, price_leg, right) + [
            _leg("SELL", right, position["short_strike"], new_expiry, qty, ns),
            _leg("BUY", right, position["long_strike"], new_expiry, qty, nl),
        ],
        "rationale": [f"Same strikes, +{added} days for ${gross:.0f} net; gives the trade "
                      f"time to recover."],
        "warnings": [],
    }


def _ic_legs(position):
    """``[(right, short, long)]`` for the two sides of an iron condor, or None."""
    sides = [("PUT", position.get("short_strike"), position.get("long_strike")),
             ("CALL", position.get("call_short"), position.get("call_long"))]
    if any(_num(s) is None or _num(l) is None for _r, s, l in sides):
        return None
    return [(r, float(s), float(l)) for r, s, l in sides]


def _pair(right, short, long, expiry, qty, price_leg, sym, closing):
    """The two legs that close (or open) one credit spread, priced; None when
    either leg has no price."""
    ps, pl = price_leg(sym, expiry, right, short), price_leg(sym, expiry, right, long)
    if ps is None or pl is None:
        return None
    if closing:
        return [_leg("BUY", right, short, expiry, qty, ps),
                _leg("SELL", right, long, expiry, qty, pl)]
    return [_leg("SELL", right, short, expiry, qty, ps),
            _leg("BUY", right, long, expiry, qty, pl)]


def _legs_cash(legs) -> float:
    """Dollars the legs take in (+) or pay out (-), before commission."""
    return round(sum((1 if l["side"] == "SELL" else -1) * l["price"] * l["qty"] * 100
                     for l in legs), 2)


def _ic_roll_out(position, mark, price_leg, new_expiry, added):
    """An iron condor's roll out: all FOUR legs to the later expiry.

    Until 2026-12-01 it rolled the put side alone while charging the close of
    the whole condor (``cv``), so the card's cash and its own legs disagreed
    (-$312 against +$34 on one test), and the paper account's ``apply_roll``
    reads only one pair, so it is advisory: place it yourself."""
    sides = _ic_legs(position)
    if sides is None:
        return None
    qty = position.get("quantity") or 1
    sym, expiry = position["symbol"], position["expiration"]
    legs = []
    for right, short, long in sides:
        for when, closing in ((expiry, True), (new_expiry, False)):
            pair = _pair(right, short, long, when, qty, price_leg, sym, closing)
            if pair is None:
                return None
            legs += pair
    gross = _legs_cash(legs)
    commission = commission_for(8, sym, qty)
    new_credit = _legs_cash([l for l in legs if l["expiry"] == new_expiry])
    width = max(abs(s - l) for _r, s, l in sides)
    return {
        "action": "roll_out",
        "label": f"Roll out {added} days",
        "apply_kind": "advisory",
        "gross_cash": gross,
        "commission": commission,
        "net_cash": round(gross - commission, 2),
        "new_max_loss": _spread_max_loss_dollars(width, qty, new_credit),
        "new_short_delta": None,
        "new_width": width,
        "new_expiry": new_expiry,
        "dte_after": (mark.get("dte") or 0) + added,
        "est_fill_legs": legs,
        "rationale": [f"Both sides, same strikes, +{added} days for ${gross:.0f} "
                      f"before commission."],
        "warnings": ["The paper account cannot apply a four-leg roll: place it yourself."],
    }


def build_roll_out_more(position, mark, price_leg, ctx) -> list:
    """The roll out at each further target (``[rescue] roll_out_more_days``)."""
    if position.get("strategy") not in ("PCS", "CCS", "IC"):
        return []
    dates = _roll_expiries(price_leg, position["symbol"], position["expiration"])
    return [c for c in (build_roll_out(position, mark, price_leg, ctx, target=t)
                        for t in dates[1:]) if c]


def build_roll_down_more(position, mark, price_leg, ctx) -> list:
    """The same-expiry roll away at each further width (``strike_roll_widths``)."""
    widths = [k for k in _trade_mgmt.rescue_choices()["strike_widths"] if k != 1]
    return [c for c in (build_roll_down(position, mark, price_leg, ctx, widths=k)
                        for k in widths) if c]


def _ic_tested(position, und):
    """``(tested, untested)`` side tuples of an iron condor by which short the
    price is nearer, or None without a price."""
    sides = _ic_legs(position)
    if sides is None or und is None:
        return None
    put, call = sides
    return (put, call) if und - put[1] <= call[1] - und else (call, put)


def _side_roll(position, mark, price_leg, side, new_short, new_long, action, label, why):
    qty = position.get("quantity") or 1
    sym, expiry = position["symbol"], position["expiration"]
    right, short, long = side
    close = _pair(right, short, long, expiry, qty, price_leg, sym, True)
    reopen = _pair(right, new_short, new_long, expiry, qty, price_leg, sym, False)
    if close is None or reopen is None:
        return None
    gross = _legs_cash(close + reopen)
    return _single_candidate(
        action, label, gross=gross, commission=commission_for(4, sym, qty),
        new_width=abs(new_short - new_long), dte_after=mark.get("dte"),
        est_fill_legs=close + reopen, rationale=[why], score=48.0)


def build_ic_side_rolls(position, mark, price_leg, ctx) -> list:
    """An iron condor's two strike rolls, each ``strike_roll_widths`` widths:
    the TESTED side moved away from the price (more room, usually a debit),
    and the UNTESTED side moved toward it (more credit, never past the price,
    so the condor is never inverted). Same expiry; advisory."""
    if position.get("strategy") != "IC":
        return []
    found = _ic_tested(position, _num(mark.get("current_underlying")))
    if found is None:
        return []
    (tr, ts, tl), (ur, us, ul) = found
    und = _num(mark.get("current_underlying"))
    expiry = position["expiration"]
    out = []
    for k in _trade_mgmt.rescue_choices()["strike_widths"]:
        w = abs(ts - tl)
        sign = -1 if tr == "PUT" else 1
        ns, nl = _sold_spread_strikes(price_leg, expiry, tr, ts + sign * k * w, w, ts)
        word = "down" if tr == "PUT" else "up"
        out.append(_side_roll(
            position, mark, price_leg, (tr, ts, tl), ns, nl, "roll_tested_side",
            f"Roll the tested {tr.lower()} side {word} {k:g} width{'s' if k != 1 else ''}",
            f"Moves the {tr.lower()} spread to {ns:.2f}/{nl:.2f}, away from the price."))
        w = abs(us - ul)
        sign = -1 if ur == "CALL" else 1           # toward the price
        ns, nl = _sold_spread_strikes(price_leg, expiry, ur, us + sign * k * w, w,
                                      None)
        if not (ns - und) * (1 if ur == "CALL" else -1) > 0 or abs(ns - und) >= abs(us - und):
            continue                                # past the price, or no closer
        word = "down" if ur == "CALL" else "up"
        out.append(_side_roll(
            position, mark, price_leg, (ur, us, ul), ns, nl, "roll_untested_side",
            f"Roll the untested {ur.lower()} side {word} {k:g} width{'s' if k != 1 else ''}",
            f"Sells the {ur.lower()} spread at {ns:.2f}/{nl:.2f}, nearer the price, "
            f"for more credit; a reversal reaches it sooner."))
    return [c for c in out if c]


def build_leg_out(position, mark, price_leg, ctx) -> list:
    """Leg out, defined-risk only: buy back a credit spread's short leg (the
    long one stays, so the most it can lose is what is already paid), or
    close one side of an iron condor. Selling a long leg would leave a naked
    short, so it is never offered."""
    strategy = position.get("strategy")
    qty = position.get("quantity") or 1
    sym, expiry = position["symbol"], position["expiration"]
    if strategy in ("PCS", "CCS"):
        right = "PUT" if strategy == "PCS" else "CALL"
        price = price_leg(sym, expiry, right, position["short_strike"])
        if price is None:
            return []
        word = right.lower()
        return [_single_candidate(
            "leg_out", f"Leg out: buy back the short {word}",
            gross=-price * 100 * qty, commission=commission_for(1, sym, qty),
            dte_after=mark.get("dte"),
            est_fill_legs=[_leg("BUY", right, position["short_strike"], expiry, qty, price)],
            rationale=[f"Keeps the long {word}: the risk stays defined, and it gains "
                       f"if the move against you continues."],
            warnings=["Costs more now than closing the spread, and needs a large move "
                      "to earn it back."], score=40.0)]
    found = _ic_tested(position, _num(mark.get("current_underlying")))
    if strategy != "IC" or found is None:
        return []
    out = []
    for (right, short, long), which in zip(found, ("tested", "untested")):
        legs = _pair(right, short, long, expiry, qty, price_leg, sym, True)
        if legs is None:
            continue
        gross = _legs_cash(legs)
        out.append(_single_candidate(
            f"close_{which}_side", f"Close the {which} {right.lower()} side",
            gross=gross, commission=commission_for(2, sym, qty),
            new_width=abs(short - long), dte_after=mark.get("dte"),
            est_fill_legs=legs,
            rationale=["Takes the loss on the side that is in trouble and keeps the "
                       "other." if which == "tested" else
                       "Takes what is left of the side that is working; the tested "
                       "side stays on alone."], score=44.0))
    return out


def build_roll_down_out(position, mark, price_leg, ctx) -> dict | None:
    strategy = position.get("strategy")
    if strategy not in ("PCS", "CCS"):
        return None
    qty = position.get("quantity") or 1
    sym = position["symbol"]
    expiry = position["expiration"]
    w = position.get("width") or abs(position["short_strike"] - position["long_strike"])
    cv = mark.get("current_value")
    if cv is None:
        return None
    new_expiry, added = _roll_expiry(price_leg, sym, expiry)
    right, new_short, new_long = _rolled_away(position, price_leg, new_expiry, w, 1)
    ns = price_leg(sym, new_expiry, right, new_short)
    nl = price_leg(sym, new_expiry, right, new_long)
    if ns is None or nl is None:
        return None
    credit_new_pc = max(0.0, ns - nl)
    gross = round((-cv + credit_new_pc) * 100 * qty, 2)
    commission = commission_for(4, sym, qty)
    # The new spread's own risk: its width less the credit IT was sold for.
    # The loss on the spread being closed is realized by the roll itself.
    new_max_loss = _spread_max_loss_dollars(w, qty, credit_new_pc * 100 * qty)
    return {
        "action": "roll_down_out",
        "label": "Roll down & out" if right == "PUT" else "Roll up & out",
        "apply_kind": "execute",
        "gross_cash": gross,
        "commission": commission,
        "net_cash": round(gross - commission, 2),
        "new_max_loss": new_max_loss,
        "new_short_delta": None,
        "new_width": w,
        "new_expiry": new_expiry,
        "dte_after": (mark.get("dte") or 0) + added,
        "est_fill_legs": _close_pair(position, mark, price_leg, right) + [
            _leg("SELL", right, new_short, new_expiry, qty, ns),
            _leg("BUY", right, new_long, new_expiry, qty, nl),
        ],
        "rationale": [f"Reopens at {new_short:g}/{new_long:g}, +{added} days, for "
                      f"${gross:.0f} net; widens breakeven and buys time."],
        "warnings": [],
    }


def build_inverted(position, mark, price_leg, ctx) -> dict | None:
    if position.get("strategy") != "IC":
        return None
    return {
        "action": "inverted",
        "label": "Go inverted (manual)",
        "apply_kind": "advisory",
        "gross_cash": 0.0,
        "commission": 0.0,
        "net_cash": 0.0,
        "new_max_loss": None,
        "new_short_delta": None,
        "new_width": None,
        "new_expiry": None,
        "dte_after": mark.get("dte"),
        "est_fill_legs": [],
        "rationale": ["Roll the untested call side DOWN past the put short to collect "
                      "width-beating credit. Discretionary strike selection — shown as "
                      "guidance; place manually."],
        "warnings": ["Sharp reversal puts the inverted short calls at risk."],
    }


def build_broken_wing(position, mark, price_leg, ctx) -> dict | None:
    """Sell the opposite spread AT the short strike with its far wing
    ``[rescue] broken_wing_widths`` widths out: a broken-wing iron butterfly.
    More credit than the even butterfly; the far wing's extra width is the
    risk it adds, still defined. Advisory (until 2026-12-01 it was a note with
    no strikes)."""
    strategy = position.get("strategy")
    if strategy not in ("PCS", "CCS"):
        return None
    qty = position.get("quantity") or 1
    sym, expiry = position["symbol"], position["expiration"]
    w = position.get("width") or abs(position["short_strike"] - position["long_strike"])
    short = position["short_strike"]
    right, sign = ("CALL", 1) if strategy == "PCS" else ("PUT", -1)
    far = short + sign * _trade_mgmt.rescue_choices()["broken_wing_widths"] * w
    legs = _pair(right, short, far, expiry, qty, price_leg, sym, False)
    if legs is None:
        return None
    gross = _legs_cash(legs)
    return _single_candidate(
        "broken_wing", "Convert to broken-wing iron butterfly",
        gross=gross, commission=commission_for(2, sym, qty),
        new_width=abs(far - short), dte_after=mark.get("dte"), est_fill_legs=legs,
        rationale=[f"Sells the {right.lower()} spread {short:.2f}/{far:.2f}: more credit "
                   f"than the even butterfly, profit centred on {short:.2f}."],
        warnings=[f"The far wing is {abs(far - short):.2f} wide: a move through "
                  f"{short:.2f} the other way can lose more than the spread you hold."],
        score=46.0)


def build_futures_hedge(position, mark, price_leg, ctx) -> dict | None:
    if ctx.get("kind") not in ("index", "futures"):
        return None
    qty = position.get("quantity") or 1
    cur_delta = mark.get("current_short_delta")
    net_delta_shares = round((cur_delta or 0.0) * 100 * qty)
    n = max(1, round(abs(net_delta_shares) / 5))
    commission = futures_commission(n)
    return {
        "action": "futures_hedge",
        "label": "Delta hedge with futures",
        "apply_kind": "advisory",
        "gross_cash": 0.0,
        "commission": commission,
        "net_cash": round(-commission, 2),
        "new_max_loss": None,
        "new_short_delta": None,
        "new_width": None,
        "new_expiry": None,
        "dte_after": mark.get("dte"),
        "est_fill_legs": [],
        "rationale": [f"Net position delta ~= {net_delta_shares} share-equivalents; "
                      f"trade ~{n} micro futures (e.g. /MES, $5/pt) to flatten without "
                      f"touching the spread."],
        "warnings": [],
    }


#############################################
# SINGLE-OPTION RESCUE (pure) — Phase 1
#############################################
#
# Coverage for the "Single" strategy family: LONG_CALL / LONG_PUT (defined risk =
# the debit paid) and NAKED_CALL / NAKED_PUT (undefined risk = the credit
# received). Advisory-only (ad-hoc has no Apply). See
# docs/plans/2026-06-23-rescue-singles-design.md.
#
# ``position`` carries ``strategy``, ``short_strike`` (the single strike),
# ``entry_credit`` (SIGNED per-share: + premium received for a naked short, −
# premium paid for a long), ``quantity``. ``mark`` carries ``current_underlying``,
# ``current_value`` (option mark per-share), ``unrealized_pnl`` (dollars),
# ``current_short_delta``, ``dte``.

_SINGLE_LONG = ("LONG_CALL", "LONG_PUT")


def assess_single_risk(position, mark, gex=None, regime=None) -> dict:
    """Classify a SINGLE-option position into ok/watch/tested/critical + 0-100
    heat. Pure, fully defensive (missing underlying/None skips that term)."""
    strategy = (position.get("strategy") or "").upper()
    strike = _num(position.get("short_strike"))
    qty = int(position.get("quantity") or 1)
    entry_credit = _num(position.get("entry_credit")) or 0.0
    und = _num(mark.get("current_underlying"))
    pnl = mark.get("unrealized_pnl")
    dte = mark.get("dte")
    d = abs(_num(mark.get("current_short_delta")) or 0.0)

    if strategy in _SINGLE_LONG:
        # defined risk = the debit paid = abs(entry_credit)
        debit_dollars = abs(entry_credit) * 100 * max(1, qty)
        loss = max(0.0, -(pnl if pnl is not None else 0.0))
        loss_frac = loss / max(1.0, debit_dollars)
        otm_depth = 0.0
        if strike and und:
            if strategy == "LONG_CALL" and und < strike:
                otm_depth = (strike - und) / strike
            elif strategy == "LONG_PUT" and und > strike:
                otm_depth = (und - strike) / strike
        heat = min(50.0, loss_frac * 60) + min(25.0, otm_depth * 300)
        if dte is not None and dte <= 5 and otm_depth > 0:
            heat += 15
        heat = max(0.0, min(100.0, heat))
        state = ("critical" if heat >= 75 else "tested" if heat >= 50
                 else "watch" if heat >= 25 else "ok")
        return {"state": state, "heat": round(heat, 1)}

    # NAKED_CALL / NAKED_PUT — undefined risk; mirror the credit-short-leg logic.
    state = "ok"
    heat = 8.0    # undefined-risk base bump
    if strike and und:
        # naked put danger = underlying falling toward/through the strike;
        # naked call = underlying rising toward/through the strike.
        gap = ((und - strike) / strike if strategy == "NAKED_PUT"
               else (strike - und) / strike)
        if gap <= 0:                       # through the short strike
            state = _max(state, "critical"); heat += 45
        elif gap <= 0.01:
            state = _max(state, "tested"); heat += 32
        elif gap <= 0.03:
            state = _max(state, "watch"); heat += 18
    if d >= 0.45:
        state = _max(state, "critical"); heat += 25
    elif d >= 0.30:
        state = _max(state, "tested"); heat += 15
    credit_dollars = entry_credit * 100 * max(1, qty)
    if credit_dollars > 0 and pnl is not None and pnl < 0:
        mult = abs(pnl) / credit_dollars
        if mult >= 2:
            heat += 14
        elif mult >= 1:
            heat += 8
    heat = max(0.0, min(100.0, heat))
    return {"state": state, "heat": round(heat, 1)}


def _single_candidate(action, label, *, gross, commission, rationale,
                      new_max_loss=None, new_expiry=None, dte_after=None,
                      new_width=None, est_fill_legs=None, context=None,
                      warnings=None, score=50.0, realized_pnl=None) -> dict:
    """Assemble a uniform (RescueCandidate-shaped) single-option candidate dict.
    All single candidates are advisory-only. ``realized_pnl`` = the P&L LOCKED IN
    by the action (set for close/partial; None otherwise)."""
    gross = round(gross, 2)
    commission = round(commission, 2)
    return {
        "action": action,
        "label": label,
        "apply_kind": "advisory",
        "gross_cash": gross,
        "commission": commission,
        "net_cash": round(gross - commission, 2),
        "realized_pnl": (round(realized_pnl, 2) if realized_pnl is not None else None),
        "new_max_loss": (round(new_max_loss, 2) if new_max_loss is not None else None),
        "new_short_delta": None,
        "new_width": new_width,
        "new_expiry": new_expiry,
        "dte_after": dte_after,
        "est_fill_legs": est_fill_legs or [],
        "rationale": list(rationale),
        "context": list(context or []),
        "warnings": list(warnings or []),
        "score": score,
    }


def _single_wheel_candidate(position, mark, strike, qty) -> dict | None:
    """"Do nothing, and let it settle into shares" — as a real menu row.

    B1's rule table names this as the tested cash-secured put's alternative to
    rolling (accept assignment and keep turning the wheel) and the covered call's
    (let the shares be called away if selling them was the plan). It is also the
    REASON those structures carry no delta or time stop: both of those fire
    exactly when this outcome becomes likely. A menu that cannot express it is
    arguing for a repair the plan never asked for.

    Zero economics on purpose — no quote, no mark, no commission — so it is the
    one row a quote gap can never remove. ``None`` for any other structure.
    """
    strategy = position.get("strategy")
    shares = 100 * max(1, qty)
    if _structures.is_short_put(strategy):
        return _single_candidate(
            "accept_assignment", "Let it assign (keep the wheel turning)",
            gross=0.0, commission=0.0, new_max_loss=None,
            dte_after=mark.get("dte"),
            rationale=[f"Do nothing. If it finishes in the money you buy "
                       f"{shares} shares at {strike:g} — the collateral is "
                       f"already reserved for exactly that — and you write "
                       f"calls against them from there.",
                       "The premium you collected is yours either way, so the "
                       "real cost basis is the strike less that credit."],
            warnings=["Assignment converts this into stock; the shares then "
                      "carry the downside, not the option."],
            score=40.0)
    if _structures.is_covered_call(strategy):
        return _single_candidate(
            "let_called_away", "Let the shares go (called away)",
            gross=0.0, commission=0.0, new_max_loss=None,
            dte_after=mark.get("dte"),
            rationale=[f"Do nothing. If it finishes in the money the {shares} "
                       f"shares are sold at {strike:g}, which is the outcome "
                       f"writing the call asked for.",
                       "You keep the premium and the gain up to the strike; "
                       "what you give up is anything above it."],
            score=40.0)
    return None


def single_candidates(position, mark, price_leg, gex=None, regime=None) -> list[dict]:
    """Build advisory rescue candidates for a single-option position. Pure; a
    candidate needing an unpriceable leg is skipped. Order: close first (the safe
    floor), then the repairs.

    Serves TWO callers. The ad-hoc single advisory (``LONG_CALL`` / ``LONG_PUT``
    / ``NAKED_CALL`` / ``NAKED_PUT``) is what it was written for; since
    2026-09-11 the paper Rescue board also routes the Income Window's structures
    here, because the spread roll builders all early-return for them and left a
    cash-secured put with "Close now" as its entire menu (gap assessment B1).
    """
    strategy = (position.get("strategy") or "").upper()
    sym = position.get("symbol")
    qty = int(position.get("quantity") or 1)
    strike = _num(position.get("short_strike"))
    expiry = position.get("expiration")
    entry_credit = _num(position.get("entry_credit")) or 0.0
    cv = mark.get("current_value")
    dte = mark.get("dte")
    # A LONG_PUT is the only put outside the put-side taxonomy (it is a bought
    # option, not a short obligation), so it is named; everything else follows
    # the structure's own side - which is what admits COVERED_CALL without a
    # fourth list of strategy names.
    right = ("PUT" if strategy == "LONG_PUT" or _structures.is_put_side(strategy)
             else "CALL")
    rword = "call" if right == "CALL" else "put"
    covered = _structures.is_covered_call(strategy)
    try:
        w = max(1, round(strike * 0.05)) if strike else 1
    except (TypeError, ValueError):
        w = 1

    out: list[dict] = []
    if strike is None:
        return out

    if strategy in _SINGLE_LONG:
        debit_dollars = abs(entry_credit) * 100 * qty
        # 1. close — sell to close, recover remaining premium (credit).
        if cv is not None:
            out.append(_single_candidate(
                "close", "Sell to close",
                gross=cv * 100 * qty, commission=commission_for(1, sym, qty),
                new_max_loss=0.0, dte_after=dte,
                realized_pnl=mark.get("unrealized_pnl"),
                rationale=["Sell to close — recover the remaining premium, "
                           "cut the loss."],
                score=60.0))
        # 2. roll_out — same strike, out to a listed expiry (debit; buys time).
        new_expiry, added = _roll_expiry(price_leg, sym, expiry)
        nl = price_leg(sym, new_expiry, right, strike) if cv is not None else None
        if cv is not None and nl is not None:
            out.append(_single_candidate(
                "roll_out", f"Roll out {added} days",
                gross=(cv - nl) * 100 * qty, commission=commission_for(2, sym, qty),
                new_expiry=new_expiry, dte_after=(dte or 0) + added,
                est_fill_legs=[_leg("SELL", right, strike, expiry, qty, cv),
                               _leg("BUY", right, strike, new_expiry, qty, nl)],
                rationale=[f"Roll out {added} days for more time (costs a debit)."],
                score=45.0))
        # 3. convert_to_vertical — sell a further-OTM same-type option → debit spread.
        far = strike + w if right == "CALL" else strike - w
        sp = price_leg(sym, expiry, right, far)
        if sp is not None:
            gross = sp * 100 * qty
            out.append(_single_candidate(
                "convert_to_vertical", f"Convert to {rword} debit spread",
                gross=gross, commission=commission_for(1, sym, qty),
                new_max_loss=max(0.0, debit_dollars - round(gross, 2)),
                new_width=w, dte_after=dte,
                est_fill_legs=[_leg("SELL", right, far, expiry, qty, sp)],
                rationale=[f"Sell a further-OTM {rword} against it → debit spread; "
                           f"recovers premium and caps the position."],
                score=52.0))
        return out

    # A SHORT option: NAKED_CALL / NAKED_PUT (ad-hoc) and the Income Window's
    # SHORT_PUT / COVERED_CALL (the paper board).
    #
    # ⚠ "undefined-risk" is kept as-is for everything but the covered call, which
    # is NOT the same claim as the taxonomy's: this app collateralises a short put
    # at the full strike notional, so the phrase is arguably wrong for one too.
    # Changing it is a copy decision on a screen this change does not otherwise
    # touch - see the design doc §4.
    undef = ("The shares cover this call." if covered
             else "This position is undefined-risk.")
    # ``away`` = further from the money on this structure's own side: DOWN for a
    # put-side short, UP for a call-side one.
    away = strike - w if right == "PUT" else strike + w
    away_word = "down" if right == "PUT" else "up"
    close_why = ("frees the shares to write another call" if covered
                 else "removes the undefined risk")
    # 1. close — buy to close (debit).
    if cv is not None:
        out.append(_single_candidate(
            "close", "Buy to close",
            gross=-(cv * 100 * qty), commission=commission_for(1, sym, qty),
            new_max_loss=0.0, dte_after=dte,
            realized_pnl=mark.get("unrealized_pnl"),
            rationale=[f"Buy to close — {close_why}."],
            context=[undef], score=60.0))
    # 2. roll — buy to close + sell a new option away & out for a credit. The
    # playbook's repair for a tested short: roll away, out, or both, FOR A CREDIT
    # (a debit roll adds risk, and sometimes taking the loss is the right answer).
    new_expiry, added = _roll_expiry(price_leg, sym, expiry)
    ns = price_leg(sym, new_expiry, right, away) if cv is not None else None
    roll_why = ("keeps the shares and widens the strike they would be called at."
                if covered else "buys room; still undefined risk.")
    if cv is not None and ns is not None:
        out.append(_single_candidate(
            "roll", f"Roll {away_word} & out",
            gross=(-cv + ns) * 100 * qty, commission=commission_for(2, sym, qty),
            new_expiry=new_expiry, dte_after=(dte or 0) + added,
            est_fill_legs=[_leg("BUY", right, strike, expiry, qty, cv),
                           _leg("SELL", right, away, new_expiry, qty, ns)],
            rationale=[f"Roll {away_word} and out for a credit — {roll_why}"],
            context=[undef],
            warnings=(["The shares are still committed to the new call."] if covered
                      else ["Position remains undefined-risk."]),
            score=45.0))
    # 3. buy_protection — buy a further-OTM same-type option → DEFINES the risk.
    # Not offered for a covered call: the shares already bound it, and buying a
    # further-OTM call only caps upside the shares have already forfeited.
    pp = None if covered else price_leg(sym, expiry, right, away)
    if pp is not None:
        gross = -(pp * 100 * qty)
        credit_dollars = entry_credit * 100 * qty
        out.append(_single_candidate(
            "buy_protection", f"Buy a further-OTM {rword} (define risk)",
            gross=gross, commission=commission_for(1, sym, qty),
            new_max_loss=max(0.0, w * 100 * qty - (credit_dollars + round(gross, 2))),
            new_width=w, dte_after=dte,
            est_fill_legs=[_leg("BUY", right, away, expiry, qty, pp)],
            rationale=[f"Buy a further-OTM {rword} → converts to a credit spread "
                       f"that DEFINES your max loss."],
            score=52.0))
    # 4. jade lizard — a short put held alone gains a call spread above (and a
    # short call a put spread below). The added spread is defined risk, and
    # when the two credits together pass its width there is no risk at all
    # on that side. Never offered against shares.
    und = _num(mark.get("current_underlying"))
    if not covered and und is not None and (
            _structures.is_short_put(strategy) or strategy == "NAKED_CALL"):
        other, sign = ("CALL", 1) if right == "PUT" else ("PUT", -1)
        edge = max(und, strike) if other == "CALL" else min(und, strike)
        target = edge + sign * max(abs(und - strike), und * 0.01)
        s1, l1 = _sold_spread_strikes(price_leg, expiry, other, target, w, edge,
                                      any_width=True)
        legs = _pair(other, s1, l1, expiry, qty, price_leg, sym, False)
        if legs is not None:
            gross = _legs_cash(legs)
            width = abs(l1 - s1)
            covered_side = entry_credit + gross / (100 * qty) >= width
            out.append(_single_candidate(
                "jade_lizard" if right == "PUT" else "reverse_jade_lizard",
                (f"Add a call spread (jade lizard)" if right == "PUT"
                 else "Add a put spread (reverse jade lizard)"),
                gross=gross, commission=commission_for(2, sym, qty), dte_after=dte,
                new_width=width, est_fill_legs=legs,
                rationale=[f"Sells the {other.lower()} spread {s1:.2f}/{l1:.2f} for more "
                           f"credit; it lowers the break-even of the {rword} you hold."],
                context=[undef],
                warnings=([] if covered_side else
                          [f"The two credits are less than the {width:g} width, so the "
                           f"{other.lower()} side can still lose a little."]),
                score=47.0))
    # 5. the wheel — do nothing and let the contract settle into (or out of)
    # shares. It is B1's documented alternative to rolling a tested income
    # position and the reason those structures carry no delta or time stop, so a
    # menu that cannot express it argues for a repair the plan never asked for.
    # Costs nothing, so it is always offered: no quote, no mark, no economics.
    out.append(_single_wheel_candidate(position, mark, strike, qty))
    return [c for c in out if c]


#############################################
# DEBIT VERTICALS (pure) — Phase 1b
#############################################
# Coverage for defined-risk DEBIT verticals: VERT_CALL_DEBIT (call debit = long
# lower call + short higher call) and VERT_PUT_DEBIT (put debit = long higher put
# + short lower put). Defined max loss = the debit paid; directional. Advisory-
# only. See docs/plans/2026-06-24-rescue-debit-verticals-design.md.
#
# ``position`` carries ``strategy``, ``long_strike`` (the LONG/directional leg),
# ``short_strike`` (the SHORT leg), ``entry_credit`` (SIGNED per-share: NEGATIVE =
# debit paid), ``quantity``. ``mark`` carries ``current_underlying``,
# ``current_value`` (spread value/share = long-leg mid − short-leg mid),
# ``unrealized_pnl`` (dollars), ``current_short_delta``, ``dte``.

_DEBIT_STRATEGIES = ("VERT_CALL_DEBIT", "VERT_PUT_DEBIT")


def assess_debit_risk(position, mark, gex=None, regime=None) -> dict:
    """Classify a DEBIT-vertical position into ok/watch/tested/critical + 0-100
    heat. A debit vertical is directional; "at-risk" = the underlying moved
    against it (toward max loss). Reuses the LONG-single heat model keyed on the
    LONG leg + a loss-fraction term. Pure, fully defensive (missing underlying/
    None skips the otm term; never raises)."""
    strategy = (position.get("strategy") or "").upper()
    long_strike = _num(position.get("long_strike"))
    qty = int(position.get("quantity") or 1)
    entry_credit = _num(position.get("entry_credit")) or 0.0
    und = _num(mark.get("current_underlying"))
    pnl = mark.get("unrealized_pnl")
    dte = mark.get("dte")

    debit_dollars = abs(entry_credit) * 100 * max(1, qty)
    loss = max(0.0, -(pnl if pnl is not None else 0.0))
    loss_frac = loss / max(1.0, debit_dollars)
    otm_depth = 0.0
    if long_strike and und:
        if strategy == "VERT_CALL_DEBIT" and und < long_strike:
            otm_depth = (long_strike - und) / long_strike
        elif strategy == "VERT_PUT_DEBIT" and und > long_strike:
            otm_depth = (und - long_strike) / long_strike
    heat = min(50.0, loss_frac * 60) + min(25.0, otm_depth * 300)
    if dte is not None and dte <= 5 and otm_depth > 0:
        heat += 15
    heat = max(0.0, min(100.0, heat))
    state = ("critical" if heat >= 75 else "tested" if heat >= 50
             else "watch" if heat >= 25 else "ok")
    return {"state": state, "heat": round(heat, 1)}


def debit_candidates(position, mark, price_leg, gex=None, regime=None) -> list[dict]:
    """Build advisory rescue candidates for a DEBIT-vertical position. Pure; a
    candidate needing an unpriceable leg is skipped. Order: close first (the safe
    floor), then the repairs. All ``apply_kind="advisory"``."""
    strategy = (position.get("strategy") or "").upper()
    sym = position.get("symbol")
    qty = int(position.get("quantity") or 1)
    L = _num(position.get("long_strike"))
    S = _num(position.get("short_strike"))
    expiry = position.get("expiration")
    entry_credit = _num(position.get("entry_credit")) or 0.0
    cv = mark.get("current_value")
    dte = mark.get("dte")
    right = "CALL" if strategy == "VERT_CALL_DEBIT" else "PUT"
    rword = "call" if right == "CALL" else "put"

    out: list[dict] = []
    if L is None or S is None:
        return out
    w = abs(S - L)
    debit_dollars = abs(entry_credit) * 100 * qty

    # 1. close — sell the spread to close, recover the remaining value (credit).
    if cv is not None:
        out.append(_single_candidate(
            "close", "Sell to close",
            gross=cv * 100 * qty, commission=commission_for(2, sym, qty),
            new_max_loss=0.0, dte_after=dte,
            realized_pnl=mark.get("unrealized_pnl"),
            est_fill_legs=[_leg("SELL", right, L, expiry, qty,
                                price_leg(sym, expiry, right, L)),
                           _leg("BUY", right, S, expiry, qty,
                                price_leg(sym, expiry, right, S))],
            rationale=["Sell to close — recover the remaining value, cut the loss."],
            score=60.0))

    # 2. roll_out — sell current + buy the same strikes at a listed later expiry
    #    (debit; time).
    new_expiry, added = _roll_expiry(price_leg, sym, expiry)
    nl = price_leg(sym, new_expiry, right, L) if cv is not None else None
    ns = price_leg(sym, new_expiry, right, S) if cv is not None else None
    if cv is not None and nl is not None and ns is not None:
        new_spread_val = nl - ns
        gross = (cv - new_spread_val) * 100 * qty      # debit (later spread richer)
        out.append(_single_candidate(
            "roll_out", f"Roll out {added} days",
            gross=gross, commission=commission_for(4, sym, qty),
            new_expiry=new_expiry, dte_after=(dte or 0) + added, new_width=w,
            est_fill_legs=[
                _leg("SELL", right, L, expiry, qty, price_leg(sym, expiry, right, L)),
                _leg("BUY", right, S, expiry, qty, price_leg(sym, expiry, right, S)),
                _leg("BUY", right, L, new_expiry, qty, nl),
                _leg("SELL", right, S, new_expiry, qty, ns)],
            rationale=[f"Roll out {added} days for more time (costs a debit)."],
            score=45.0))

    # 3. convert_to_butterfly — sell an equal-width spread beyond the short strike
    #    → credit that reduces the net debit and caps the position.
    far = S + w if right == "CALL" else S - w
    sp_s = price_leg(sym, expiry, right, S)
    sp_f = price_leg(sym, expiry, right, far)
    if sp_s is not None and sp_f is not None:
        credit = max(0.0, sp_s - sp_f)
        gross = credit * 100 * qty
        out.append(_single_candidate(
            "convert_to_butterfly", f"Convert to {rword} butterfly",
            gross=gross, commission=commission_for(2, sym, qty),
            new_max_loss=round(max(0.0, debit_dollars - round(gross, 2)), 2),
            new_width=w, dte_after=dte,
            est_fill_legs=[_leg("SELL", right, S, expiry, qty, sp_s),
                           _leg("BUY", right, far, expiry, qty, sp_f)],
            rationale=[f"Sell a further {rword} spread → butterfly; recovers "
                       f"premium and reduces the net debit."],
            score=52.0))

    # 4. convert_to_condor — sell that spread further out instead: less credit,
    #    a zone of prices between the two short strikes rather than one.
    sign = 1 if right == "CALL" else -1
    gap = _trade_mgmt.rescue_verdict()["condor_gap_widths"]
    c_s, c_l = _sold_spread_strikes(price_leg, expiry, right, S + sign * w * gap, w, S)
    sp_s = price_leg(sym, expiry, right, c_s)
    sp_f = price_leg(sym, expiry, right, c_l)
    if sp_s is not None and sp_f is not None:
        gross = max(0.0, sp_s - sp_f) * 100 * qty
        out.append(_single_candidate(
            "convert_to_condor", f"Convert to {rword} condor",
            gross=gross, commission=commission_for(2, sym, qty),
            new_max_loss=round(max(0.0, debit_dollars - round(gross, 2)), 2),
            new_width=w, dte_after=dte,
            est_fill_legs=[_leg("SELL", right, c_s, expiry, qty, sp_s),
                           _leg("BUY", right, c_l, expiry, qty, sp_f)],
            rationale=[f"Sell a {rword} spread further out → condor; less premium "
                       f"back, full profit anywhere between "
                       f"{min(S, c_s):.2f} and {max(S, c_s):.2f}."],
            score=51.0))

    choices = _trade_mgmt.rescue_choices()
    # 5. broken-wing butterfly — the butterfly with its far wing further out.
    far = S + sign * choices["broken_wing_widths"] * w
    legs = _pair(right, S, far, expiry, qty, price_leg, sym, False)
    if legs is not None:
        gross = _legs_cash(legs)
        out.append(_single_candidate(
            "convert_to_broken_wing", f"Convert to broken-wing {rword} butterfly",
            gross=gross, commission=commission_for(2, sym, qty), dte_after=dte,
            new_width=abs(far - S), est_fill_legs=legs,
            rationale=[f"Sells the {rword} spread {S:.2f}/{far:.2f}: more back than the "
                       f"butterfly, profit centred on {S:.2f}."],
            warnings=[f"A {'rise' if sign > 0 else 'fall'} past {S:.2f} toward "
                      f"{far:.2f} can lose more than the spread you hold."],
            score=46.0))

    # 6. strike roll — the same spread moved toward the price, same expiry.
    und = _num(mark.get("current_underlying"))
    if und is not None and und != (L + S) / 2:
        toward = 1 if und > (L + S) / 2 else -1
        for k in choices["strike_widths"]:
            nL, nS = L + toward * k * w, S + toward * k * w
            close = [_leg("SELL", right, L, expiry, qty, price_leg(sym, expiry, right, L)),
                     _leg("BUY", right, S, expiry, qty, price_leg(sym, expiry, right, S))]
            pl, ps = price_leg(sym, expiry, right, nL), price_leg(sym, expiry, right, nS)
            if pl is None or ps is None or None in (price_leg(sym, expiry, right, L),
                                                    price_leg(sym, expiry, right, S)):
                continue
            legs = close + [_leg("BUY", right, nL, expiry, qty, pl),
                            _leg("SELL", right, nS, expiry, qty, ps)]
            way = "up" if toward > 0 else "down"
            out.append(_single_candidate(
                "roll_strikes", f"Move the spread {way} {k:g} width{'s' if k != 1 else ''}",
                gross=_legs_cash(legs), commission=commission_for(4, sym, qty),
                new_width=w, dte_after=dte, est_fill_legs=legs,
                rationale=[f"Moves the {rword} spread to {nL:.2f}/{nS:.2f}, nearer the "
                           f"price; costs a debit."], score=44.0))

    # 7. leg out — buy back the short leg; the long stays, so the risk stays defined.
    ps = price_leg(sym, expiry, right, S)
    if ps is not None:
        out.append(_single_candidate(
            "leg_out", f"Leg out: buy back the short {rword}",
            gross=-ps * 100 * qty, commission=commission_for(1, sym, qty), dte_after=dte,
            est_fill_legs=[_leg("BUY", right, S, expiry, qty, ps)],
            rationale=[f"Leaves the long {rword} on its own: no cap on the gain, and "
                       f"the most it can lose is what is already paid."],
            warnings=["Costs more now and needs a large move to earn it back."],
            score=40.0))
    return out


#############################################
# SINGLE-TYPE RANGE STRUCTURES (pure) — Phase 1c
#############################################
# Coverage for defined-risk DEBIT range structures made of ONE option type:
# CONDOR_CALL / CONDOR_PUT (long condor: long K1, short K2, short K3, long K4) and
# BUTTERFLY_CALL / BUTTERFLY_PUT (long 1-2-1 fly: long K1, short 2×K2, long K3).
# Defined max loss = the debit paid; neutral/range (profit in the body / between the
# inner shorts). Advisory-only. See
# docs/plans/2026-07-14-rescue-condor-butterfly-design.md.
#
# ``position`` carries ``strategy``, ``legs`` (PER-UNIT: [{right, side, strike, qty}]),
# ``entry_credit`` (SIGNED per-share: NEGATIVE = debit paid), ``quantity`` (units).
# ``mark`` carries ``current_underlying``, ``current_value`` (structure value/share =
# Σ sign·mid·qty over the legs), ``unrealized_pnl`` (dollars), ``dte``.

_RANGE_STRATEGIES = ("CONDOR_CALL", "CONDOR_PUT", "BUTTERFLY_CALL", "BUTTERFLY_PUT")


def _range_center_halfwidth(legs) -> tuple:
    """Profit-zone center + half-width for a range structure, from its legs.

    center = midpoint of the SHORT strikes (the fly body / the two condor inner
    shorts); half_width = center → the nearest LONG strike (wing). Returns
    ``(None, None)`` when the strikes are degenerate/missing. Pure."""
    shorts = [_num(l.get("strike")) for l in (legs or []) if l.get("side") == "short"]
    longs = [_num(l.get("strike")) for l in (legs or []) if l.get("side") == "long"]
    shorts = [s for s in shorts if s is not None]
    longs = [w for w in longs if w is not None]
    if not shorts or not longs:
        return (None, None)
    center = sum(shorts) / len(shorts)
    half_width = min(abs(w - center) for w in longs)
    if half_width <= 0:
        return (center, None)
    return (center, half_width)


def assess_range_risk(position, mark, gex=None, regime=None) -> dict:
    """Classify a single-type RANGE structure (condor/butterfly) into
    ok/watch/tested/critical + 0-100 heat. A long range structure loses when the
    underlying leaves the profit zone toward a wing. Pure, fully defensive (missing
    underlying / degenerate strikes skip the range term; never raises)."""
    legs = position.get("legs") or []
    qty = int(position.get("quantity") or 1)
    entry_credit = _num(position.get("entry_credit")) or 0.0
    und = _num(mark.get("current_underlying"))
    pnl = mark.get("unrealized_pnl")
    dte = mark.get("dte")

    debit_dollars = abs(entry_credit) * 100 * max(1, qty)
    loss = max(0.0, -(pnl if pnl is not None else 0.0))
    loss_frac = loss / max(1.0, debit_dollars)

    center, half_width = _range_center_halfwidth(legs)
    range_frac = 0.0
    if und is not None and center is not None and half_width:
        range_frac = abs(und - center) / half_width

    heat = min(50.0, loss_frac * 60) + min(35.0, range_frac * 35)
    if dte is not None and dte <= 5 and range_frac > 0.8:
        heat += 15
    heat = max(0.0, min(100.0, heat))
    state = ("critical" if heat >= 75 else "tested" if heat >= 50
             else "watch" if heat >= 25 else "ok")
    return {"state": state, "heat": round(heat, 1)}


def range_candidates(position, mark, price_leg, gex=None, regime=None) -> list[dict]:
    """Build advisory rescue candidates for a single-type RANGE structure. Pure; a
    candidate needing an unpriceable leg is skipped. Order: close first (the safe
    floor), then roll_out. All ``apply_kind="advisory"``."""
    legs = position.get("legs") or []
    sym = position.get("symbol")
    qty = int(position.get("quantity") or 1)
    expiry = position.get("expiration")
    cv = mark.get("current_value")
    dte = mark.get("dte")
    strategy = (position.get("strategy") or "").upper()
    word = "condor" if "CONDOR" in strategy else "butterfly"

    out: list[dict] = []
    if not legs:
        return out
    n = len(legs)

    def _side_word(leg):
        return "SELL" if leg.get("side") == "long" else "BUY"

    # 1. close — sell/close the whole structure, recover the remaining value (credit).
    if cv is not None:
        out.append(_single_candidate(
            "close", "Close the structure",
            gross=cv * 100 * qty, commission=commission_for(n, sym, qty),
            new_max_loss=0.0, dte_after=dte,
            realized_pnl=mark.get("unrealized_pnl"),
            est_fill_legs=[
                _leg(_side_word(l), l.get("right"), l.get("strike"), expiry,
                     qty * int(l.get("qty") or 1),
                     price_leg(sym, expiry, l.get("right"), l.get("strike")))
                for l in legs],
            rationale=[f"Close the {word} — recover the remaining value, cut the loss."],
            score=60.0))

    # 2. roll_out — close the structure + reopen the SAME strikes at a listed later
    #    expiry (debit; time).
    new_expiry, added = _roll_expiry(price_leg, sym, expiry)
    new_mids = ([price_leg(sym, new_expiry, l.get("right"), l.get("strike"))
                 for l in legs] if cv is not None else [None])
    if cv is not None and all(m is not None for m in new_mids):
        # structure value = +long −short (matches ``cv`` from compute).
        new_cv = sum((1.0 if l.get("side") == "long" else -1.0)
                     * m * int(l.get("qty") or 1)
                     for l, m in zip(legs, new_mids))
        gross = (cv - new_cv) * 100 * qty          # debit (later structure richer)
        roll_legs = []
        for l in legs:
            roll_legs.append(_leg(_side_word(l), l.get("right"), l.get("strike"),
                                  expiry, qty * int(l.get("qty") or 1),
                                  price_leg(sym, expiry, l.get("right"), l.get("strike"))))
        for l, m in zip(legs, new_mids):
            # reopen: original side at the later expiry.
            open_side = "BUY" if l.get("side") == "long" else "SELL"
            roll_legs.append(_leg(open_side, l.get("right"), l.get("strike"),
                                  new_expiry, qty * int(l.get("qty") or 1), m))
        out.append(_single_candidate(
            "roll_out", f"Roll out {added} days",
            gross=gross, commission=commission_for(2 * n, sym, qty),
            new_expiry=new_expiry, dte_after=(dte or 0) + added,
            est_fill_legs=roll_legs,
            rationale=[f"Roll the {word} out {added} days for more time in the range "
                       f"(costs a debit)."],
            score=45.0))

    # 3. strike roll — the whole structure moved toward the price, same expiry.
    center, half = _range_center_halfwidth(legs)
    und = _num(mark.get("current_underlying"))
    if cv is not None and center is not None and half and und is not None and und != center:
        toward = 1 if und > center else -1
        for k in _trade_mgmt.rescue_choices()["strike_widths"]:
            shift = toward * k * half
            close, reopen = [], []
            for l in legs:
                n = qty * int(l.get("qty") or 1)
                strike = _num(l.get("strike"))
                old = price_leg(sym, expiry, l.get("right"), strike)
                new = price_leg(sym, expiry, l.get("right"), strike + shift)
                if old is None or new is None:
                    break
                close.append(_leg(_side_word(l), l.get("right"), strike, expiry, n, old))
                reopen.append(_leg("BUY" if l.get("side") == "long" else "SELL",
                                   l.get("right"), strike + shift, expiry, n, new))
            else:
                way = "up" if toward > 0 else "down"
                out.append(_single_candidate(
                    "roll_strikes", f"Move the {word} {way} {k:g} "
                    f"width{'s' if k != 1 else ''}",
                    gross=_legs_cash(close + reopen),
                    commission=commission_for(2 * n_legs(legs), sym, qty),
                    dte_after=dte, est_fill_legs=close + reopen,
                    rationale=[f"Centres the {word} on {center + shift:.2f}, nearer the "
                               f"price; costs a debit."], score=44.0))
    return out


def n_legs(legs) -> int:
    """Option legs in a range structure's order (its unit's leg count)."""
    return len(legs)


#############################################
# ORCHESTRATOR (pure)
#############################################

_BUILDERS = [build_close, build_partial_close, build_narrow, build_convert_ic,
             build_convert_butterfly, build_broken_wing, build_roll_down,
             build_roll_down_more, build_roll_out, build_roll_out_more,
             build_roll_down_out, build_ic_side_rolls, build_leg_out,
             build_inverted, build_futures_hedge]


def _annotate(candidate, ctx) -> dict:
    """The engine notes and the two blanket warnings every candidate carries,
    whichever family built it. Shared by both paths below so a delegated menu
    cannot quietly lose the board's context line."""
    own = list(candidate.get("context") or [])
    candidate["context"] = [n for n in ctx["notes"] if n not in own] + own
    if ctx.get("assignment_risk") and "assignment" not in " ".join(candidate.get("warnings", [])).lower():
        candidate.setdefault("warnings", []).append("Assignment risk on this instrument.")
    if candidate.get("net_cash", 0.0) < 0 and "debit" not in " ".join(candidate.get("warnings", [])).lower():
        candidate.setdefault("warnings", []).append("Net debit — costs money to apply.")
    return candidate


def rescue_candidates(position, mark, price_leg, gex=None, regime=None,
                      underlying=None, earnings_date=None, earnings_status=None,
                      today=None) -> list[dict]:
    """Build, annotate, score, and rank every applicable rescue action. Pure;
    never raises (a failing builder is dropped).

    ``earnings_date`` / ``earnings_status`` are threaded straight to
    ``strategic_context`` so the board's context line can name a report landing
    before expiry (gap assessment B7). They affect NOTES only - no candidate is
    added, removed or re-scored by them, because this book's own outcome data
    does not reproduce an earnings penalty.
    """
    ctx = strategic_context(position, gex, regime,
                            underlying or mark.get("current_underlying"),
                            earnings_date=earnings_date,
                            earnings_status=earnings_status, today=today)
    # The Income Window's single-leg structures go to the single-option builders.
    # Every spread builder early-returns for them - a roll needs a long leg to
    # re-price - so before this they came back with "Close now" and nothing else,
    # while the repairs the playbook actually prescribes for a tested short (roll
    # away, roll out, define the risk, or take the shares) sat unused one function
    # away. They keep ``single_candidates``'s own scores: those are advisory rows
    # with no new max loss or width for ``score_candidate`` to rank on.
    if _structures.is_single_leg(position.get("strategy")):
        try:
            single = single_candidates(position, mark, price_leg, gex, regime)
        except Exception:
            # Keeps this function's "never raises" contract. ⚠ An empty menu here
            # is indistinguishable from "nothing applies" - the same degrade the
            # spread path takes when every builder fails - so read a blank board
            # as "look at the journal", not as "no repair exists".
            single = []
        out = [_annotate(c, ctx) for c in single if c]
        out.sort(key=lambda x: x["score"], reverse=True)
        return out
    out = []
    for fn in _BUILDERS:
        # A builder answers one candidate, None, or (the ones with a choice of
        # date or width) a list.
        try:
            found = fn(position, mark, price_leg, ctx)
        except Exception:
            found = None
        for c in (found if isinstance(found, list) else [found]):
            if not c:
                continue
            _annotate(c, ctx)
            c["score"] = score_candidate(c, position.get("max_loss_total"),
                                         mark.get("current_short_delta"), ctx)
            out.append(c)
    out.sort(key=lambda x: x["score"], reverse=True)
    return out


# ── what a candidate IS, apart from its prices (audit AR-08) ─────────────────

def _leg_identity(leg):
    """``(side, right, strike, expiry, qty)`` for one fill leg, or None when it
    is not a usable leg."""
    if not isinstance(leg, dict):
        return None
    strike = leg.get("strike")
    if isinstance(strike, bool) or not isinstance(strike, (int, float)) \
            or not math.isfinite(strike):
        return None
    qty = leg.get("qty")
    if isinstance(qty, bool) or not isinstance(qty, int):
        qty = 0
    return (str(leg.get("side") or ""), str(leg.get("right") or ""),
            float(strike), str(leg.get("expiry") or ""), qty)


def candidate_key(candidate):
    """What ``candidate`` IS: its action and the contracts it trades, in any
    order. Prices, cash and risk are not part of it. None for anything that is
    not a candidate.

    ``rescue_apply`` finds the service's own candidate with it: the page names
    a row of the menu, and the row applied is the one the service built."""
    if not isinstance(candidate, dict):
        return None
    action = candidate.get("action")
    if not isinstance(action, str) or not action:
        return None
    legs = candidate.get("est_fill_legs")
    if legs is None:
        legs = []
    if not isinstance(legs, list):
        return None
    ids = [_leg_identity(leg) for leg in legs]
    if any(i is None for i in ids):
        return None
    return (action, tuple(sorted(ids)))


def find_candidate(advisory, wanted):
    """The advisory's OWN candidate dict with ``wanted``'s identity, or None:
    no advisory, nothing matching, or (it should never happen) more than one."""
    key = candidate_key(wanted)
    rows = advisory.get("candidates") if isinstance(advisory, dict) else None
    if key is None or not isinstance(rows, list):
        return None
    found = [c for c in rows if candidate_key(c) == key]
    return found[0] if len(found) == 1 else None
