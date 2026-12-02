"""The moves that keep more of a gain, for the Portfolio page's Review button.

The rescue engine (``rescue.py``) builds the menu for a trade in trouble: close,
roll away, narrow, convert. A trade that is WORKING has moves of its own that
menu lacks, and this module builds them, priced from the live chain through the
same ``price_leg`` and in the same card shape, so the page draws them with the
rescue card and copies them as ThinkorSwim text with ``tos_rescue``:

* **A credit spread rolled in** (put credit spread up, call credit spread
  down) one or more widths toward the price, same expiry, same width, while the
  new short strike stays out of the money: the gain so far is kept in the cash
  the roll takes in, and the new spread sells richer premium.
* **A short option rolled in** the same way, one step (the rescue engine's 5%
  of the strike) at a time.
* **A winning long option rolled** further out of the money, same expiry:
  takes cash off the table and keeps a smaller bet on the move going on.
* **A winning debit spread** (2026-12-02): part of it closed (half the
  contracts, rounded down; the rescue engine's debit menu has no partial
  close), and the whole spread rolled one or more widths further in the
  direction it is winning, same expiry, for cash out. The new strikes are the
  chain's LISTED strikes nearest the arithmetic ones: NVDA's 2026-12-07 chain
  lists a dollar apart below 150 and 2.50 apart above it, so a 162.50/152.50
  spread rolled down a width is 152.50/143.00, not the unlisted 142.50.

They are offered only while the trade shows an open profit. Iron condors and
butterflies get none here: their review is the rescue menu.

:func:`reword_for_gain` gives a winner's Close and partial close words that
describe taking a gain rather than a stop, and names what a close LOCKS IN
after its commission rather than the open profit before it.

PURE: reads nothing but its arguments (the pricer is handed in). Imports
nothing from ``compute``.
"""
from __future__ import annotations

from services import _degrade
from services.options_svc import rescue as _rescue
from services.options_svc.commission import commission_for
from shared.numeric import parsed_finite as _num

_CREDIT_SPREADS = ("PCS", "CCS")
_SHORT_SINGLES = ("NAKED_PUT", "NAKED_CALL")
_LONG_SINGLES = ("LONG_CALL", "LONG_PUT")
_DEBIT_SPREADS = ("VERT_CALL_DEBIT", "VERT_PUT_DEBIT")


def _plural(k, word):
    return f"{k} {word}{'' if k == 1 else 's'}"


def _listed(price_leg, expiry, right) -> list[float]:
    """The strikes the chain lists for ``expiry`` and ``right``, from the
    pricer's ``chain_for`` (``compute._make_leg_pricer`` has one); empty when it
    has none or the chain cannot be read."""
    chain_for = getattr(price_leg, "chain_for", None)
    if not callable(chain_for):
        return []
    try:
        chain = chain_for(expiry) or {}
        key = "callExpDateMap" if right == "CALL" else "putExpDateMap"
        found = set()
        for by_strike in (chain.get(key) or {}).values():
            found.update(float(k) for k in by_strike or {})
        return sorted(found)
    except (TypeError, ValueError, AttributeError):
        return []


def _nearest(strikes, target, toward):
    """The listed strike nearest ``target``; on a tie the one nearer
    ``toward``. ``target`` itself when nothing is listed."""
    if not strikes:
        return target
    return min(strikes, key=lambda k: (round(abs(k - target), 6), abs(k - toward)))


def _single_step(strike) -> float:
    """The rescue engine's step for a single option: 5% of the strike, at
    least 1 (``rescue.single_candidates``)."""
    return max(1, round(strike * 0.05))


def _spread_roll_in(spec, mark, price_leg, steps):
    sym, expiry = spec["symbol"], spec["expiration"]
    qty = int(spec.get("quantity") or 1)
    short, long_ = _num(spec.get("short_strike")), _num(spec.get("long_strike"))
    entry = _num(spec.get("entry_credit"))
    und = _num(mark.get("current_underlying"))
    if None in (short, long_, entry, und):
        return []
    put = spec["strategy"] == "PCS"
    right, rword = ("PUT", "put") if put else ("CALL", "call")
    width = abs(short - long_)
    toward = 1 if put else -1            # a put spread moves up, a call spread down
    if width <= 0:
        return []
    held_s, held_l = price_leg(sym, expiry, right, short), price_leg(sym, expiry, right, long_)
    if held_s is None or held_l is None:
        return []
    out = []
    for k in range(1, steps + 1):
        new_s, new_l = short + toward * k * width, long_ + toward * k * width
        if (put and new_s >= und) or (not put and new_s <= und):
            break                        # the new short would be in the money
        ps, pl = price_leg(sym, expiry, right, new_s), price_leg(sym, expiry, right, new_l)
        if ps is None or pl is None:
            continue
        legs = [_rescue._leg("BUY", right, short, expiry, qty, held_s),
                _rescue._leg("SELL", right, long_, expiry, qty, held_l),
                _rescue._leg("SELL", right, new_s, expiry, qty, ps),
                _rescue._leg("BUY", right, new_l, expiry, qty, pl)]
        gross = _rescue._legs_cash(legs)
        if gross <= 0:
            continue                     # rolling in for a debit buys nothing
        collected = entry * 100 * qty + gross
        new_max_loss = max(0.0, width * 100 * qty - collected)
        way = "up" if put else "down"
        out.append(_rescue._single_candidate(
            "roll_in", f"Roll {way} {_plural(k, 'width')} for more credit",
            gross=gross, commission=commission_for(4, sym, qty),
            new_max_loss=new_max_loss, new_width=width, dte_after=mark.get("dte"),
            est_fill_legs=legs,
            rationale=[f"Closes the {rword} spread and sells {new_s:.2f}/{new_l:.2f}, "
                       f"nearer the price, same expiry, for {gross:.2f} more in."],
            warnings=["Nearer the price: a smaller move now reaches the short strike."],
            score=55.0 - k))
    return out


def _short_roll_in(spec, mark, price_leg, steps):
    sym, expiry = spec["symbol"], spec["expiration"]
    qty = int(spec.get("quantity") or 1)
    strike = _num(spec.get("short_strike"))
    und = _num(mark.get("current_underlying"))
    cv = _num(mark.get("current_value"))
    if None in (strike, und, cv):
        return []
    put = spec["strategy"] == "NAKED_PUT"
    right, rword = ("PUT", "put") if put else ("CALL", "call")
    step = _single_step(strike)
    out = []
    for k in range(1, steps + 1):
        new = strike + (k * step if put else -k * step)
        if (put and new >= und) or (not put and new <= und):
            break
        price = price_leg(sym, expiry, right, new)
        if price is None:
            continue
        legs = [_rescue._leg("BUY", right, strike, expiry, qty, cv),
                _rescue._leg("SELL", right, new, expiry, qty, price)]
        gross = _rescue._legs_cash(legs)
        if gross <= 0:
            continue
        way = "up" if put else "down"
        out.append(_rescue._single_candidate(
            "roll_in", f"Roll the short {rword} {way} {_plural(k, 'step')} for more credit",
            gross=gross, commission=commission_for(2, sym, qty),
            dte_after=mark.get("dte"), est_fill_legs=legs,
            rationale=[f"Buys back the {strike:.2f} {rword} and sells the {new:.2f}, "
                       f"nearer the price, same expiry, for {gross:.2f} more in."],
            warnings=["Nearer the price: a smaller move now reaches the short strike.",
                      "Still undefined risk."],
            score=53.0 - k))
    return out


def _long_take_cash(spec, mark, price_leg, steps):
    sym, expiry = spec["symbol"], spec["expiration"]
    qty = int(spec.get("quantity") or 1)
    strike = _num(spec.get("short_strike"))
    cv = _num(mark.get("current_value"))
    if None in (strike, cv):
        return []
    call = spec["strategy"] == "LONG_CALL"
    right, rword = ("CALL", "call") if call else ("PUT", "put")
    step = _single_step(strike)
    out = []
    for k in range(1, steps + 1):
        new = strike + (k * step if call else -k * step)
        if new <= 0:
            break
        price = price_leg(sym, expiry, right, new)
        if price is None:
            continue
        legs = [_rescue._leg("SELL", right, strike, expiry, qty, cv),
                _rescue._leg("BUY", right, new, expiry, qty, price)]
        gross = _rescue._legs_cash(legs)
        if gross <= 0:
            continue
        way = "up" if call else "down"
        out.append(_rescue._single_candidate(
            "take_cash_roll", f"Roll {way} {_plural(k, 'step')} and take cash out",
            gross=gross, commission=commission_for(2, sym, qty),
            new_max_loss=price * 100 * qty, dte_after=mark.get("dte"),
            est_fill_legs=legs,
            rationale=[f"Sells the {strike:.2f} {rword} and buys the {new:.2f}: "
                       f"takes {gross:.2f} off the table and keeps a smaller bet "
                       f"on the move going on."],
            warnings=["The new option needs a further move to be worth more."],
            score=54.0 - k))
    return out


def _debit_take_part(spec, mark, price_leg):
    """Half the contracts of a winning debit spread sold to close."""
    sym, expiry = spec["symbol"], spec["expiration"]
    qty = int(spec.get("quantity") or 1)
    long_, short = _num(spec.get("long_strike")), _num(spec.get("short_strike"))
    entry, pnl = _num(spec.get("entry_credit")), _num(mark.get("unrealized_pnl"))
    if qty < 2 or None in (long_, short, entry, pnl):
        return []
    right = "CALL" if spec["strategy"] == "VERT_CALL_DEBIT" else "PUT"
    pl, ps = price_leg(sym, expiry, right, long_), price_leg(sym, expiry, right, short)
    if pl is None or ps is None:
        return []
    n = qty // 2
    legs = [_rescue._leg("SELL", right, long_, expiry, n, pl),
            _rescue._leg("BUY", right, short, expiry, n, ps)]
    gross = _rescue._legs_cash(legs)
    if gross <= 0:
        return []
    left = qty - n
    return [_rescue._single_candidate(
        "partial_close", f"Close {n} of {qty} contracts (take part off)",
        gross=gross, commission=commission_for(2, sym, n),
        new_max_loss=abs(entry) * 100 * left, dte_after=mark.get("dte"),
        realized_pnl=pnl * n / qty, est_fill_legs=legs,
        rationale=[f"Banks part of the gain; the other {_plural(left, 'contract')} "
                   f"keep working."],
        score=56.0)]


def _debit_roll_cash(spec, mark, price_leg, steps):
    """A winning debit spread rolled ``k`` widths further the way it is
    winning (a put spread down, a call spread up), same expiry, on listed
    strikes, for cash out."""
    sym, expiry = spec["symbol"], spec["expiration"]
    qty = int(spec.get("quantity") or 1)
    long_, short = _num(spec.get("long_strike")), _num(spec.get("short_strike"))
    if None in (long_, short) or long_ == short:
        return []
    call = spec["strategy"] == "VERT_CALL_DEBIT"
    right, rword = ("CALL", "call") if call else ("PUT", "put")
    sign = 1 if call else -1             # a call spread wins up, a put spread down
    width = abs(short - long_)
    held_l, held_s = price_leg(sym, expiry, right, long_), price_leg(sym, expiry, right, short)
    if held_l is None or held_s is None:
        return []
    strikes = _listed(price_leg, expiry, right)
    out, seen = [], set()
    for k in range(1, steps + 1):
        new_l = _nearest(strikes, long_ + sign * k * width, long_)
        far = [s for s in strikes if sign * (s - new_l) > 1e-9] if strikes else []
        new_s = _nearest(far, new_l + sign * width, new_l)
        if sign * (new_l - long_) <= 1e-9 or sign * (new_s - new_l) <= 1e-9 \
                or (new_l, new_s) in seen or new_s <= 0:
            continue
        seen.add((new_l, new_s))
        pl, ps = price_leg(sym, expiry, right, new_l), price_leg(sym, expiry, right, new_s)
        if pl is None or ps is None:
            continue
        legs = [_rescue._leg("SELL", right, long_, expiry, qty, held_l),
                _rescue._leg("BUY", right, short, expiry, qty, held_s),
                _rescue._leg("BUY", right, new_l, expiry, qty, pl),
                _rescue._leg("SELL", right, new_s, expiry, qty, ps)]
        gross = _rescue._legs_cash(legs)
        if gross <= 0:
            continue
        way = "up" if call else "down"
        out.append(_rescue._single_candidate(
            "take_cash_roll", f"Roll {way} {_plural(k, 'width')} and take cash out",
            gross=gross, commission=commission_for(4, sym, qty),
            new_max_loss=max(0.0, (pl - ps) * 100 * qty), new_width=abs(new_s - new_l),
            dte_after=mark.get("dte"), est_fill_legs=legs,
            rationale=[f"Sells the {long_:.2f}/{short:.2f} {rword} spread and buys the "
                       f"{new_l:.2f}/{new_s:.2f}, same expiry: takes {gross:.2f} off the "
                       f"table and keeps a smaller bet on the move going on."],
            warnings=["The new spread needs a further move to be worth more."],
            score=54.0 - k))
    return out


def moves(spec, mark, price_leg, steps=2) -> list[dict]:
    """The gain-side moves for the trade ``spec`` (the rescue spec), or ``[]``
    while the trade shows no open profit or has none of these structures.

    ``mark`` is ``{"current_underlying", "current_value", "unrealized_pnl",
    "dte"}``; ``price_leg(symbol, expiry, right, strike)`` a mid or None. A move
    whose leg has no price is left out. Never raises."""
    try:
        pnl = _num((mark or {}).get("unrealized_pnl"))
        strategy = (spec or {}).get("strategy")
        if pnl is None or pnl <= 0 or not spec.get("symbol") or not spec.get("expiration"):
            return []
        steps = max(1, int(steps))
        if strategy in _CREDIT_SPREADS:
            return _spread_roll_in(spec, mark, price_leg, steps)
        if strategy in _SHORT_SINGLES:
            return _short_roll_in(spec, mark, price_leg, steps)
        if strategy in _LONG_SINGLES:
            return _long_take_cash(spec, mark, price_leg, steps)
        if strategy in _DEBIT_SPREADS:
            return (_debit_take_part(spec, mark, price_leg)
                    + _debit_roll_cash(spec, mark, price_leg, steps))
        return []
    except Exception:  # noqa: BLE001 - the review keeps the rescue menu
        _degrade.degraded("options.gain_moves")
        return []


def reword_for_gain(candidates, pnl) -> list[dict]:
    """``candidates`` with a WINNER's Close and partial close worded as taking
    the gain (the rescue engine words them as a stop). Copies; a losing or
    unpriced trade's are returned unchanged."""
    pnl = _num(pnl)
    out = []
    for c in candidates or []:
        if not isinstance(c, dict):
            continue
        c = dict(c)
        if pnl is not None and pnl > 0:
            if c.get("action") == "close":
                c["label"] = "Close now and keep the gain"
                locked = _num((c.get("outcome") or {}).get("locked"))
                c["rationale"] = [
                    f"Locks in {locked:,.2f} after the commission to close, and ends "
                    f"all further risk." if locked is not None else
                    f"Banks the open profit of {pnl:,.2f} before the commission to "
                    f"close, and ends all further risk."]
            elif c.get("action") == "partial_close":
                c["label"] = str(c.get("label") or "").replace("(scale down)",
                                                               "(take part off)")
                c["rationale"] = ["Banks part of the gain; the rest keeps working."]
        out.append(c)
    return out
