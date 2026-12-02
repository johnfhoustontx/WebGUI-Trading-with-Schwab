"""Which conversion fits a losing spread better: the condor or the butterfly.

Both conversions sell a second spread against the one held. The butterfly
sells it at the held short strike (more credit, one price to land on); the
condor sells it further away (less credit, a zone to land in). A rescue menu
that offers both gets one verdict:

1. **Expected result** decides (``rescue_outcome``'s ``expected``): the
   probability-weighted average of where the whole trade ends. The higher one
   wins when they differ by more than ``close_call_frac`` of the sold spread's
   width in dollars.
2. Inside that margin it is a close call and the **market read** decides.
   With no lean either way there is no pick, and the verdict says so.

The market read is four plain observations, each leaning to one shape or
neither: dealer gamma, a gamma wall at the butterfly's strike close to expiry,
the market-wide trend, and an earnings report before expiry. It is a rule of
thumb: the app has not measured it. When the expected result decides, the
market read is still reported, and a disagreement is said.

⚠ The expected result prices every strike at ONE volatility (the expiry's
at-the-money one), so the gap between two conversions is mostly the skew: how
much richer than that each sold option is. It is not a forecast of direction.

PURE: every input is an argument. Imports nothing from ``compute``.
"""
from __future__ import annotations

from shared.numeric import parsed_finite as _num

CONDOR_ACTIONS = ("convert_ic", "convert_to_condor")
BUTTERFLY_ACTIONS = ("convert_butterfly", "convert_to_butterfly")
CONDOR, BUTTERFLY = "condor", "butterfly"
_OTHER = {CONDOR: BUTTERFLY, BUTTERFLY: CONDOR}
_TRENDING = {"bullish": "bullish", "bearish": "bearish"}


def money(value):
    v = round(float(value), 2) + 0.0
    return f"{'-' if v < 0 else ''}${abs(v):,.2f}"


def pair(candidates):
    """``{"condor": candidate, "butterfly": candidate}``, or None unless the
    menu has both and they are different trades."""
    out = {}
    for cand in candidates or []:
        action = cand.get("action")
        if action in CONDOR_ACTIONS:
            out.setdefault(CONDOR, cand)
        elif action in BUTTERFLY_ACTIONS:
            out.setdefault(BUTTERFLY, cand)
    if len(out) != 2 or _contracts(out[CONDOR]) == _contracts(out[BUTTERFLY]):
        return None
    return out


def _contracts(cand):
    return sorted((str(l.get("side")), str(l.get("right")), _num(l.get("strike")) or 0.0,
                   str(l.get("expiry"))) for l in cand.get("est_fill_legs") or [])


def _sold(cand):
    return next((l for l in cand.get("est_fill_legs") or []
                 if str(l.get("side")).upper() == "SELL"), {})


def _read(lean, text):
    return {"lean": lean, "text": text}


def market_reads(*, body, spot=None, gex=None, regime=None, dte=None,
                 earnings_inside=False, settings):
    """The observations, each ``{"lean": "condor" | "butterfly", "text"}``.
    One whose inputs are missing is left out, never counted as neutral."""
    out = []
    gex = gex if isinstance(gex, dict) else {}
    spot, flip = _num(spot), _num(gex.get("flip"))
    # A zero or missing net total is a chain Schwab sent without Greeks or open
    # interest: its flip and walls are no reading.
    trusted = bool(_num(gex.get("net_total")))
    if trusted and spot and flip:
        if spot > flip:
            out.append(_read(BUTTERFLY, f"Price is above the gamma flip ({flip:,.2f}): "
                             "dealer hedging tends to hold it in place"))
        elif spot < flip:
            out.append(_read(CONDOR, f"Price is below the gamma flip ({flip:,.2f}): "
                             "dealer hedging tends to stretch its moves"))
    days = _num(dte)
    if trusted and body and days is not None and 0 <= days <= settings["pin_days"]:
        for name in ("put_wall", "call_wall"):
            wall = _num(gex.get(name))
            if wall and abs(wall - body) / body <= settings["pin_pct"]:
                out.append(_read(BUTTERFLY, f"The {name.replace('_', ' ')} ({wall:,.2f}) sits at "
                                 f"the butterfly's {body:,.2f} strike close to expiry"))
                break
    state = str((regime or {}).get("trend_state") or "").lower()
    confidence = _num((regime or {}).get("trend_confidence"))
    if confidence is not None and confidence >= settings["regime_confidence"]:
        if state == "neutral":
            out.append(_read(BUTTERFLY, "The market-wide trend reads neutral"))
        elif state in _TRENDING:
            out.append(_read(CONDOR, f"The market-wide trend reads {_TRENDING[state]}: price "
                             "is less likely to settle at one strike"))
    if earnings_inside:
        out.append(_read(CONDOR, "Earnings report before expiry: a large move in either "
                         "direction is more likely"))
    return out


def lean_of(reads):
    """``"condor"``, ``"butterfly"``, or None with no read or an even split."""
    score = sum(1 if r["lean"] == BUTTERFLY else -1 for r in reads)
    return BUTTERFLY if score > 0 else CONDOR if score < 0 else None


def _zone(outcome):
    """``(low, high)`` of the one price range that ends at a profit, or None."""
    zones = (outcome or {}).get("zone") or []
    if len(zones) != 1:
        return None
    lo, hi = zones[0]
    return (lo, hi) if hi is not None else None


def _move_line(outcomes, spot):
    """How the expected move to expiry compares with each profit range."""
    move = _num((outcomes[BUTTERFLY] or {}).get("expected_move"))
    spot = _num(spot)
    if move is None or spot is None:
        return None
    parts = []
    for shape in (CONDOR, BUTTERFLY):
        zone = _zone(outcomes[shape])
        if zone is None:
            parts.append(f"the {shape} has no single profit range")
        else:
            parts.append(f"the {shape} profits from {zone[0]:,.2f} to {zone[1]:,.2f}")
    return (f"Price is {spot:,.2f} and the expected move to expiry is "
            f"±{move:,.2f}; {', '.join(parts)}")


def judge(candidates, hold=None, *, spot=None, gex=None, regime=None, dte=None,
          earnings_inside=False, settings):
    """The verdict dict, or None when the menu does not offer both shapes.

    ``{"pick": "condor" | "butterfly" | None, "basis": "expected" | "market" |
    None, "lean", "action", "headline", "reasons": [text], "expected": {...}}``
    """
    found = pair(candidates)
    if found is None:
        return None
    outcomes = {s: c.get("outcome") or {} for s, c in found.items()}
    labels = {s: str(c.get("label") or s) for s, c in found.items()}
    expected = {s: _num(o.get("expected")) for s, o in outcomes.items()}
    sold = _sold(found[BUTTERFLY])
    reads = market_reads(body=_num(sold.get("strike")), spot=spot, gex=gex,
                         regime=regime, dte=dte, earnings_inside=earnings_inside,
                         settings=settings)
    lean = lean_of(reads)

    known = all(v is not None for v in expected.values())
    pick = basis = None
    close_call = False
    if known:
        gap = expected[CONDOR] - expected[BUTTERFLY]
        width = _num(found[BUTTERFLY].get("new_width")) or 0.0
        contracts = _num(sold.get("qty")) or 0.0
        margin = settings["close_call_frac"] * width * 100 * contracts
        close_call = abs(gap) <= margin
        if not close_call:
            pick, basis = (CONDOR if gap > 0 else BUTTERFLY), "expected"
    if pick is None and lean is not None:
        pick, basis = lean, "market"

    compare = "" if not known else (
        f"Expected result: {CONDOR} {money(expected[CONDOR])}, "
        f"{BUTTERFLY} {money(expected[BUTTERFLY])}")
    if basis == "expected":
        headline = (f"The {pick} fits better ({labels[pick]}). Its expected result is "
                    f"{money(expected[pick])} against {money(expected[_OTHER[pick]])}.")
        compare = ""
    elif basis == "market":
        why = "The expected results are too close to call" if close_call \
            else "There is no expected result to compare"
        headline = f"{why}; the market read leans to the {pick} ({labels[pick]})."
    elif close_call:
        headline = "Too close to call, and the market read does not lean either way."
    else:
        headline = "Not enough to judge: no expected result and no market lean."

    reasons = [f"{compare}."] if compare else []
    moved = _move_line(outcomes, spot)
    if moved:
        reasons.append(f"{moved}.")
    for r in reads:
        reasons.append(f"Market read, leans {r['lean']}: {r['text']}.")
    if not reads:
        reasons.append("Market read: no reading.")
    elif basis == "expected":
        if lean is None:
            reasons.append("The market read is split.")
        elif lean == pick:
            reasons.append("The market read agrees.")
        else:
            reasons.append(f"The market read disagrees: it leans to the {lean}.")
    if known:
        reasons.extend(_alternatives(candidates, hold, max(expected.values()) + margin))
    return {"pick": pick, "basis": basis, "lean": lean,
            "action": found[pick]["action"] if pick else None,
            "expected": expected, "headline": headline, "reasons": reasons}


def _alternatives(candidates, hold, bar):
    """Say when closing or doing nothing is expected to end better than either
    by more than the close-call margin (``bar`` is the better one plus it): a
    few dollars is the conversion's own commission."""
    out = []
    for cand in candidates:
        if cand.get("action") == "close":
            locked = _num((cand.get("outcome") or {}).get("locked"))
            if locked is not None and locked > bar:
                out.append(f"Closing now locks in {money(locked)}, better than the expected "
                           "result of either conversion.")
            break
    held = _num((hold or {}).get("expected"))
    if held is not None and held > bar:
        out.append(f"Doing nothing has an expected result of {money(held)}, better than "
                   "either conversion.")
    return out


def order(candidates, verdict):
    """The menu with the picked conversion ahead of the other one. The two
    swap places AND scores, so a card's score still falls down the menu."""
    pick = (verdict or {}).get("pick")
    found = pair(candidates)
    if pick is None or found is None:
        return candidates
    better, worse = found[pick], found[_OTHER[pick]]
    at_better = next(i for i, c in enumerate(candidates) if c is better)
    at_worse = next(i for i, c in enumerate(candidates) if c is worse)
    if at_better < at_worse:
        return candidates
    out = list(candidates)
    out[at_worse] = {**better, "score": worse.get("score")}
    out[at_better] = {**worse, "score": better.get("score")}
    return out
