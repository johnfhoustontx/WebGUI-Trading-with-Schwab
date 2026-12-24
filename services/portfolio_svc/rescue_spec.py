"""One Holdings option trade as the spec the rescue engine reads, for the
Rescue button on its Options row (``[rescue]`` in ``config/portfolio.toml``).

The page cannot work a trade's structure out (Tier 1 imports no engine), so
the service puts it on the row: the same ``{symbol, strategy, short_strike,
long_strike, expiration, quantity, entry_credit}`` the Rescue page's Ad-hoc
tab sends (``options_svc.compute.compute_rescue_adhoc``). The page hands it
back on ``cmd:options`` unchanged. It holds nothing the row does not already
show except the structure code and the signed opening price, and never an
account.

A butterfly goes up as the engine's range family (per-contract ``legs``), an
iron condor or iron butterfly as ``IC``. A ratio backspread has no family in
the engine, so its row gets neither button.

PURE: reads nothing but its argument.
"""
from services.portfolio_svc import compute  # noqa: F401  (puts portfolio-analyzer on sys.path)
from shared.numeric import parsed_finite as _num

from src import grouping as _grouping  # noqa: E402

_COMBINED = _grouping.COMBINED_KINDS

#: (right, opened for a credit?) -> the engine's code for a vertical.
_SPREADS = {("P", True): "PCS", ("C", True): "CCS",
            ("C", False): "VERT_CALL_DEBIT", ("P", False): "VERT_PUT_DEBIT"}
#: (right, held long?) -> the engine's code for a single option.
_SINGLES = {("C", True): "LONG_CALL", ("P", True): "LONG_PUT",
            ("C", False): "NAKED_CALL", ("P", False): "NAKED_PUT"}


def _whole(value):
    """``value`` as a whole number of contracts of 1 or more, else None."""
    n = _num(value)
    if n is None or abs(n) < 1 or abs(n) != int(abs(n)):
        return None
    return int(abs(n))


def spec_for(group):
    """The rescue spec for one ``grouping`` option group, or None when the
    engine could not read it: no expiration or strike, a fractional or zero
    contract count, or no opening price.

    ``entry_credit`` is per share and SIGNED the engine's way: positive for a
    credit taken in, negative for a debit paid."""
    if not isinstance(group, dict):
        return None
    right, expiry = group.get("right"), group.get("expiry")
    symbol = str(group.get("underlying") or "").strip().upper()
    legs = group.get("legs") or []
    quantity = _whole(group.get("contracts"))
    iron = group.get("kind") == "condor"
    if (right not in ("C", "P") and not iron) or not expiry or not symbol \
            or quantity is None:
        return None
    out = {"symbol": symbol, "expiration": expiry, "quantity": quantity}
    if group.get("kind") == "backspread":
        return None                     # the engine has no family for it
    if group.get("kind") in _COMBINED:
        return _combined_spec(group, out)
    if group.get("kind") == "spread":
        credit = group.get("credit")
        short, long_ = _num(group.get("short_strike")), _num(group.get("long_strike"))
        if len(legs) != 2 or credit is None or short is None or long_ is None:
            return None
        sold, bought = _num(legs[0].get("avg_price")), _num(legs[1].get("avg_price"))
        if sold is None or bought is None:
            return None
        entry = sold - bought
        # A credit spread took money in and a debit spread paid it: opening
        # prices that say otherwise are not a price to rescue from.
        if (entry > 0) != bool(credit) or entry == 0:
            return None
        out.update(strategy=_SPREADS[(right, bool(credit))],
                   short_strike=short, long_strike=long_, entry_credit=entry)
        return out
    strikes = group.get("strikes") or ()
    held = _num(group.get("contracts"))
    price = _num(legs[0].get("avg_price")) if len(legs) == 1 else None
    if len(strikes) != 1 or price is None or not abs(price) > 0:
        return None
    is_long = held > 0
    out.update(strategy=_SINGLES[(right, is_long)], short_strike=float(strikes[0]),
               entry_credit=-abs(price) if is_long else abs(price))
    return out


def _combined_spec(group, out):
    """The spec for a butterfly or a long put / call condor (the engine's
    range family: per-contract ``legs``, a NEGATIVE entry) or an iron condor / iron butterfly (``IC``,
    a positive entry). None when a leg cannot be read."""
    quantity = out["quantity"]
    legs = []
    for leg in group.get("legs") or []:
        occ = _grouping.parse_option_symbol(leg.get("symbol"))
        held = _num(leg.get("quantity"))
        if occ is None or not held or abs(held) % quantity:
            return None
        legs.append({"right": "CALL" if occ["right"] == "C" else "PUT",
                     "side": "long" if held > 0 else "short",
                     "strike": occ["strike"], "qty": int(abs(held) // quantity)})
    entry = _grouping.net_entry(group)
    if entry is None or not entry > 0:
        return None
    if group["kind"] == "butterfly":
        if [(l["side"], l["qty"]) for l in legs] != [("long", 1), ("short", 2), ("long", 1)]:
            return None
        out.update(strategy=f"BUTTERFLY_{legs[0]['right']}", legs=legs,
                   entry_credit=-entry)
        return out
    if group.get("right") in ("C", "P"):
        # A one-right condor: the engine knows the LONG one (longs outside, a
        # debit) and has no family for the short one.
        if group.get("credit") is not False or [(l["side"], l["qty"]) for l in legs] != [
                ("long", 1), ("short", 1), ("short", 1), ("long", 1)]:
            return None
        out.update(strategy=f"CONDOR_{legs[0]['right']}", legs=legs,
                   entry_credit=-entry)
        return out
    by = {(l["right"], l["side"]): l["strike"] for l in legs}
    if len(legs) != 4 or len(by) != 4 or any(l["qty"] != 1 for l in legs):
        return None
    out.update(strategy="IC", short_strike=by[("PUT", "short")],
               long_strike=by[("PUT", "long")], call_short=by[("CALL", "short")],
               call_long=by[("CALL", "long")], entry_credit=entry)
    return out


def title_for(group):
    """The dialog's name for the trade: ``NVDA Put Credit Spread 170.00 /
    165.00 · 2026-12-18``."""
    if group.get("kind") in _COMBINED:
        strikes = " / ".join(f"{k:,.2f}" for k in group.get("strikes") or ())
    elif group.get("kind") == "spread":
        strikes = f"{group['short_strike']:,.2f} / {group['long_strike']:,.2f}"
    else:
        strikes = " / ".join(f"{k:,.2f}" for k in group.get("strikes") or ())
    return (f"{group.get('underlying')} {group.get('label')} {strikes} "
            f"· {group.get('expiry')}")
