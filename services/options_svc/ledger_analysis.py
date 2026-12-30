"""The Paper Ledger's Analyze for a row that is not a PCS, CCS or iron condor.

``trade_analyzer`` reads a short strike and a credit, so it knows those three and
raised ``Unknown strategy`` for everything else the Ledger holds: every debit
trade, and the structures a trade idea can be. Such a row is priced from its own
stored legs (``structure_marks``, as the Ledger marks it), and the verdict is the
answer of the code that would really close it - ``idea_ledger.apply_mark`` for a
self-managed row, ``ledger_exits.decide`` for the operator's own - so Analyze
cannot advise one thing while the Ledger does another.

READ-ONLY: no store is written and the row is never changed. The result has the
keys ``compute.analyze_paper`` reads from ``trade_analyzer.analyze_trade``. It
imports nothing from ``compute`` (that file has a line ceiling).
"""
import datetime as _dt
from zoneinfo import ZoneInfo

from services.options_svc import idea_ledger as _ideas
from services.options_svc import ledger_exits as _exits
from services.options_svc import profit_trail as _trail
from shared import paper_limits as _paper_limits
from shared.numeric import finite as _finite
from shared.structures import normalise as _normalise
from shared.symbols import schwab_symbol as _schwab_symbol

_CT = ZoneInfo("America/Chicago")

#: The structures ``trade_analyzer`` can read. They keep that analyzer.
CREDIT_SPREADS = ("PCS", "CCS", "IC")

_GREEKS = ("delta", "gamma", "theta", "vega")


def handles(trade) -> bool:
    """Is ``trade`` a row this module analyzes: legs stored, not a credit spread?"""
    t = trade or {}
    return bool(t.get("legs")) and _normalise(t.get("strategy")) not in CREDIT_SPREADS


def _money(value) -> str:
    return f"{'-' if value < 0 else '+'}${abs(value):,.2f}"


def _contract(chain, leg):
    """The chain's contract for ``leg``, the strike matched as a number."""
    leg_map = chain.get("callExpDateMap" if leg["kind"] == "call" else "putExpDateMap")
    for strikes in (leg_map or {}).values():
        for key, contracts in (strikes or {}).items():
            strike = _finite_text(key)
            if strike is not None and abs(strike - leg["strike"]) < 1e-6 and contracts:
                return contracts[0]
    return None


def _finite_text(value):
    try:
        return _finite(float(value))
    except (TypeError, ValueError):
        return None


def net_greeks(legs, chains) -> dict:
    """The position's own Greeks per contract (long +, short -). A Greek any leg
    lacks is ``None``: a partial sum is not the position's figure."""
    import signal_repricer
    out = {}
    for name in _GREEKS:
        read = signal_repricer._READ_GREEK.get(name, signal_repricer._finite_greek)
        total = 0.0
        for leg in legs:
            value = read((_contract(chains[leg["expiration"]], leg) or {}).get(name))
            if value is None:
                total = None
                break
            total += (value if leg["side"] == "long" else -value) * leg["qty"]
        out[name] = None if total is None else round(total, 4)
    return out


def _lines(stop, target) -> str:
    parts = []
    if stop is not None:
        parts.append(f"stop at {_money(stop)}")
    if target is not None:
        parts.append(f"target at {_money(target)}")
    return " and ".join(parts)


def _idea_verdict(trade, pnl, now):
    """A self-managed row's: its own stop and target lines, then the trail."""
    _row, hit = _ideas.apply_mark(trade, pnl, now)       # returns a copy
    stop, target = _finite(trade.get("stop_pnl")), _finite(trade.get("target_pnl"))
    stop = None if stop is None else -stop
    if hit == "STOP":
        return "CLOSE", f"{_money(pnl)} per contract is past its stop at {_money(stop)}", target
    if hit == "TARGET":
        return ("TAKE PROFIT",
                f"{_money(pnl)} per contract has reached its target at {_money(target)}", target)
    if hit == "TRAIL":
        return ("TAKE PROFIT" if pnl > 0 else "CLOSE",
                f"{_money(pnl)} per contract: the profit has fallen back from its best "
                "far enough for the trailing stop to close it", target)
    return "HOLD", _hold_text(pnl, stop, target), target


def _own_verdict(trade, rep, now):
    """The operator's own row's: the Ledger's exit decision on this mark."""
    import signal_recommender
    pnl = rep["unrealized_pnl"]
    protect = signal_recommender.protect_inputs(
        "ledger", _trail.best(trade.get("mfe_pnl"), pnl), now)
    ctx = _exits.exit_ctx(trade, rep, now.date())
    levels = signal_recommender.exit_levels({**ctx, **protect}) if ctx else {}
    stop, target = levels.get("stop"), levels.get("target")
    rec = _exits.decide(trade, rep, now.date(), protect)
    if rec is None:
        return "HOLD", _hold_text(pnl, stop, target), target
    action = "TAKE PROFIT" if rec["action"] == "TAKE_PROFIT" else "CLOSE"
    return action, f"{_money(pnl)} per contract: {rec['reason']}", target


def _hold_text(pnl, stop, target) -> str:
    lines = _lines(stop, target)
    return (f"{_money(pnl)} per contract"
            + (f", with its {lines}" if lines else ", with no stop or target set"))


def _breakeven(stored):
    """One breakeven as a number; two stay the stored ``"a / b"`` text."""
    number = _finite_text(stored)
    return number if number is not None else (stored or None)


def analyze(client, trade, now=None) -> dict:
    """``trade`` analyzed on live chains. Raises ``RuntimeError`` naming what is
    missing when it cannot be priced: a partial mark is never shown."""
    import signal_repricer
    import structure_marks

    now = now or _dt.datetime.now(_CT)
    row = {**trade, "legs_json": trade.get("legs")}
    legs = structure_marks.legs_of(row)
    if legs is None:
        raise RuntimeError("the trade's legs cannot be read")
    symbol, chains = _schwab_symbol(trade["symbol"]), {}
    expirations = structure_marks.expirations(legs)
    for exp in expirations:
        chains[exp] = signal_repricer._fetch_chain(
            client, symbol, exp, max_age=_paper_limits.mark_chain_max_age_sec())
        if not chains[exp] or chains[exp].get("status") == "FAILED":
            raise RuntimeError(f"No option chain for {trade['symbol']} exp {exp}")
    rep = structure_marks.value_from_chains(row, chains, legs)
    if rep.get("error") or rep.get("unrealized_pnl") is None:
        raise RuntimeError(rep.get("error") or "the trade has no entry price")

    pnl = rep["unrealized_pnl"]                          # per contract
    qty = int(trade.get("quantity") or 1)
    action, rationale, target = (
        _idea_verdict(trade, pnl, now) if _ideas.is_self_managed(trade)
        else _own_verdict(trade, rep, now))

    max_profit = _finite(trade.get("max_profit_total"))
    max_profit = max_profit / qty if max_profit is not None and max_profit > 0 else None

    def of_max(value):
        return (None if value is None or max_profit is None
                else round(value / max_profit * 100.0, 1))

    return {
        "verdict": {"action": action, "rationale": rationale},
        "position": {
            "unrealized_pnl": round(pnl * qty, 2),
            "unrealized_pnl_pct": of_max(pnl),
            "underlying_now": rep.get("current_underlying"),
            "dte_remaining": max(
                (_dt.date.fromisoformat(expirations[0]) - now.date()).days, 0),
        },
        "profit_target": {"target_pct": of_max(target),
                          "breakeven": _breakeven(trade.get("breakeven"))},
        "greeks": {"current": net_greeks(legs, chains)},
        "market": {"atm_iv": signal_repricer.atm_iv(chains[expirations[0]])},
        # One minus a net delta is a credit spread's shorthand for its odds.
        "delta_is_odds": False,
    }
