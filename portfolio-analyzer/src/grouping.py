"""Group one account's positions into Shares, Options and Other.

Pure (no network, no GUI), like ``view_model``. The Holdings tab shows each
account on its own, and inside an account:

* **Shares** - stocks and exchange-traded funds (Schwab's ``EQUITY`` and
  ``COLLECTIVE_INVESTMENT``).
* **Options** - each option position, except that a long leg and a short leg of
  the SAME underlying, expiration and right (call or put) are paired into ONE
  vertical spread, which is either a credit or a debit spread.
* **Other** - anything else Schwab lists (futures, bonds, money market), so no
  position is ever dropped from the page.

**How legs pair.** Schwab reports each contract as its own position and says
nothing about which legs were opened together. The account's ORDERS do, so legs
one order names pair first, for as many contracts as it names, when the
positions carry that (``pairs``, put there by ``services/portfolio_svc/
stop_alerts.py``). What is left is inferred, the way a broker's own position
view does it: within one account, underlying,
expiration and right, the long/short pair with the CLOSEST strikes pairs first,
then the next closest, until one side runs out. Contracts pair one for one; a
leg with more contracts than its partner pairs the partner's count and the rest
stays a single option. Two expirations never pair (a calendar stays two
options).

**A leg split between groups is split by its LOTS** when the position carries
them (``lots``, rebuilt from the account's fills by ``src/lots.py``): each
pair takes the lots of both legs opened on the SAME day first, then the oldest.
A part's entry price, unrealized P/L and day P/L are then its own lots' (the
fees, and anything else Schwab's figures hold beyond the fills, spread per
contract so the parts still add up to the leg). A leg with no lots is split by
contract count. The SOFI 13.50 put of 2026-12-02 (22 sold 12-01 with one
spread, 20 sold that morning with another) is why: by count, the spread opened
that morning read the leg's blended price and a share of the older day.

**Two spreads that are one trade become one row** (``combine_spreads``,
2026-12-01; ``config/portfolio.toml [holdings] combine``). Within one account,
underlying and expiration, and only with the SAME number of contracts:

* a debit spread and a credit spread of one right that share their SHORT
  strike, with equal wings, are a **butterfly** (long the wings, short the
  body twice): what a debit spread becomes when the rescue sells a credit
  spread against it. Unequal wings stay two spreads.
* a put credit spread and a call credit spread, the put short strike at or
  below the call short strike, are an **iron condor**; with the two short
  strikes equal, an **iron butterfly**.
* a debit spread and a credit spread of one right, with equal wings and
  strikes apart, the two shorts side by side in the middle, are a **put (or
  call) condor**: what Schwab fills as one CONDOR order (the AAPL 330 / 327.5
  / 322.5 / 320 put condor of 2026-12-18 showed as two spreads). With the two
  longs in the middle it is a short condor, a credit. Unequal wings stay two
  spreads.

**A credit spread and as many more of its long leg are a ratio backspread**
(2026-12-24; the same switch): short one, long two further out of the money,
the Strategy Finder's Backspread. The pairs above take the two longs one at a
time, so it showed as a credit spread and a lone long option, and the stop
order on the whole trade was judged against the half. Exactly one to two; any
other count stays apart, and so does a front ratio (short two), whose spare
short is naked. Unlike every other group its credit or debit is read from the
OPENING PRICES (the strikes cannot say), and what it is worth can change sign,
so its mark is SIGNED (:func:`group_value`).

A combined group has ``kind`` ``"butterfly"``, ``"condor"`` or
``"backspread"``, its ``strikes``
ascending, ``right`` None for an iron structure (a one-right condor keeps
its right), and ``legs`` with the two
halves of a shared contract merged back into one position part.

**Credit or debit is decided by the strikes, never by today's prices**: a put
spread short the HIGHER strike, or a call spread short the LOWER strike, took in
premium when it opened (credit); the other way round it paid (debit).
"""
from __future__ import annotations

import re

from shared import portfolio_config as _portfolio_config
from shared.numeric import parsed_finite as _parsed_finite

#: Asset types the Shares group holds.
SHARE_TYPES = ("EQUITY", "COLLECTIVE_INVESTMENT", "ETF")

#: Contract multiplier: an option's quoted price is per share of 100.
OPTION_MULTIPLIER = 100

#: The kinds :func:`combine_spreads` makes from two groups.
COMBINED_KINDS = ("butterfly", "condor", "backspread")

# OCC option symbol as Schwab sends it: root padded to six, YYMMDD, C/P, the
# strike times 1000 in eight digits ("SPY   261218P00600000").
_OCC_RE = re.compile(r"^\s*([A-Z0-9.$/]{1,6})\s*(\d{2})(\d{2})(\d{2})([CP])(\d{8})\s*$")

# The four verticals, by (right, credit?), each named by its right and by
# which way the money went.
_SPREAD_NAME = {
    ("P", True): "Put Credit Spread",
    ("C", True): "Call Credit Spread",
    ("C", False): "Call Debit Spread",
    ("P", False): "Put Debit Spread",
}
_RIGHT_WORD = {"C": "Call", "P": "Put"}


def parse_option_symbol(symbol):
    """``{"root", "expiry", "right", "strike"}`` for an OCC symbol, else None.

    ``expiry`` is ISO (``"2026-12-18"``), ``right`` is ``"C"`` or ``"P"``, and
    ``strike`` is a float. Anything that is not an OCC symbol is None, never a
    raise: one odd position must not take the page down.
    """
    if not isinstance(symbol, str):
        return None
    m = _OCC_RE.match(symbol.upper())
    if not m:
        return None
    root, yy, mm, dd, right, strike = m.groups()
    return {"root": root, "expiry": f"20{yy}-{mm}-{dd}", "right": right,
            "strike": int(strike) / 1000.0}


def _num(value) -> float:
    """``value`` as a float, or 0.0 when it is no reading. NaN, the infinities
    and a bool are no reading: a NaN market value made the group's ``nan``."""
    out = _parsed_finite(value)
    return 0.0 if out is None else out


def _part(position: dict, contracts: float, taken=None) -> dict:
    """``position`` cut to ``contracts`` of its contracts (sign kept).

    With ``taken`` (the lots this part holds, from :func:`_take`) the part is
    priced from those lots (:func:`_lot_part`). Otherwise market value and P&L
    scale by the share of contracts kept, and the average price, per
    contract, does not.
    """
    qty = _num(position.get("quantity"))
    if taken is not None and qty and abs(contracts) < abs(qty):
        return _lot_part(position, contracts, taken)
    if not qty or abs(contracts) >= abs(qty):
        return dict(position)
    frac = abs(contracts) / abs(qty)
    out = dict(position)
    out["quantity"] = contracts if qty > 0 else -abs(contracts)
    for key in ("market_value", "day_pl", "total_pl"):
        if position.get(key) is not None:
            out[key] = _num(position.get(key)) * frac
    return out


def _lots_of(position):
    """The position's lots when they add up to its quantity, else None."""
    lots = position.get("lots")
    qty = _num(position.get("quantity"))
    if not isinstance(lots, list) or not lots or not qty:
        return None
    try:
        if abs(sum(float(lot["qty"]) for lot in lots) - qty) > 1e-9:
            return None
    except (KeyError, TypeError, ValueError):
        return None
    return lots


def _take(avail, n, dates=()) -> list:
    """``n`` contracts from ``avail`` (``[[left, lot], ...]``, oldest first,
    consumed in place): lots dated in ``dates`` first, then the oldest.
    ``[(lot, contracts)]``, contracts as a magnitude."""
    out = []
    for want_dated in (True, False):
        for entry in avail:
            if n <= 1e-9:
                return out
            left, lot = entry
            if left <= 1e-9 or (want_dated and lot.get("date") not in dates):
                continue
            q = min(left, n)
            entry[0] -= q
            n -= q
            out.append((lot, q))
    return out


def _match(avail_s, avail_l, n):
    """The lots a pair of ``n`` contracts takes from its short and its long
    leg (``None`` for a leg without lots): those opened on the same day as
    lots of the other leg first, then the oldest."""
    if avail_s is None or avail_l is None:
        return (None if avail_s is None else _take(avail_s, n),
                None if avail_l is None else _take(avail_l, n))
    taken_s, taken_l = [], []
    left = n
    dates = sorted({e[1].get("date") for e in avail_s if e[0] > 1e-9}
                   & {e[1].get("date") for e in avail_l if e[0] > 1e-9})
    for date in dates:
        q = min(left,
                sum(e[0] for e in avail_s if e[1].get("date") == date),
                sum(e[0] for e in avail_l if e[1].get("date") == date))
        if q > 1e-9:
            taken_s += _take(avail_s, q, (date,))
            taken_l += _take(avail_l, q, (date,))
            left -= q
    if left > 1e-9:
        taken_s += _take(avail_s, left)
        taken_l += _take(avail_l, left)
    return taken_s, taken_l


def _lot_estimates(position, lots_q):
    """``(total, day)`` the slices ``[(lot, contracts)]`` made, from their
    own prices; ``day`` is None when a lot held overnight needs a close the
    position does not carry."""
    qty = _num(position.get("quantity"))
    per = _num(position.get("market_value")) / qty      # per signed contract
    close = _parsed_finite(position.get("prev_close"))
    total, day = 0.0, 0.0
    for lot, q in lots_q:
        signed = q if qty > 0 else -q
        value = per * signed
        paid = signed * _num(lot.get("price")) * OPTION_MULTIPLIER
        total += value - paid
        if day is None:
            continue
        if lot.get("today"):
            day += value - paid
        elif close is None:
            day = None
        else:
            day += value - signed * close * OPTION_MULTIPLIER
    return total, day


def _lot_part(position, contracts, taken) -> dict:
    """``position`` cut to the lots ``taken``: each figure is the lots' own,
    plus the part's share by contract count of what the whole leg's figure
    holds beyond its lots (fees, mostly), so the parts add up to the leg."""
    qty = _num(position.get("quantity"))
    frac = abs(contracts) / abs(qty)
    every = [(lot, abs(_num(lot.get("qty")))) for lot in position["lots"]]
    whole_total, whole_day = _lot_estimates(position, every)
    part_total, part_day = _lot_estimates(position, taken)
    out = {k: v for k, v in position.items() if k != "lots"}
    out["quantity"] = contracts if qty > 0 else -abs(contracts)
    value = _num(position.get("market_value")) * frac
    out["market_value"] = value
    total = part_total + (_num(position.get("total_pl")) - whole_total) * frac
    out["total_pl"] = total
    if part_day is None or whole_day is None:
        out["day_pl"] = _num(position.get("day_pl")) * frac
    else:
        out["day_pl"] = part_day + (_num(position.get("day_pl")) - whole_day) * frac
    out["avg_price"] = abs(value - total) / (abs(contracts) * OPTION_MULTIPLIER)
    return out


def _single(position: dict, occ: dict) -> dict:
    qty = _num(position.get("quantity"))
    side = "Long" if qty > 0 else "Short"
    return {
        "kind": "single",
        "underlying": position.get("underlying") or occ["root"],
        "expiry": occ["expiry"],
        "right": occ["right"],
        "label": f"{side} {_RIGHT_WORD[occ['right']]}",
        "strikes": (occ["strike"],),
        "contracts": qty,
        "legs": [position],
        "credit": None,
    }


def _spread(short: dict, long_: dict, contracts: float, occ_s: dict, occ_l: dict) -> dict:
    right = occ_s["right"]
    if right == "P":
        credit = occ_s["strike"] > occ_l["strike"]
    else:
        credit = occ_s["strike"] < occ_l["strike"]
    return {
        "kind": "spread",
        "underlying": short.get("underlying") or occ_s["root"],
        "expiry": occ_s["expiry"],
        "right": right,
        "label": _SPREAD_NAME[(right, credit)],
        "strikes": tuple(sorted((occ_s["strike"], occ_l["strike"]))),
        "short_strike": occ_s["strike"],
        "long_strike": occ_l["strike"],
        "contracts": contracts,
        "legs": [_part(short, -contracts), _part(long_, contracts)],
        "credit": credit,
    }


def _merged_legs(*groups) -> list:
    """The groups' leg parts as one list, two parts of the SAME contract
    (a butterfly's body, sold once in each spread) merged into one."""
    out: dict = {}
    for group in groups:
        for leg in group["legs"]:
            sym = leg.get("symbol")
            if sym not in out:
                out[sym] = dict(leg)
                continue
            have = out[sym]
            # two lot-priced parts can differ in price: weight it by contracts
            a, b = abs(_num(have.get("quantity"))), abs(_num(leg.get("quantity")))
            if a + b and have.get("avg_price") is not None and leg.get("avg_price") is not None:
                have["avg_price"] = (_num(have["avg_price"]) * a
                                     + _num(leg["avg_price"]) * b) / (a + b)
            have["quantity"] = _num(have.get("quantity")) + _num(leg.get("quantity"))
            for key in ("market_value", "day_pl", "total_pl"):
                if have.get(key) is not None or leg.get(key) is not None:
                    have[key] = _num(have.get(key)) + _num(leg.get(key))
    return sorted(out.values(),
                  key=lambda p: (parse_option_symbol(p.get("symbol")) or {}).get("strike", 0.0))


def _combined(kind, label, right, credit, *groups) -> dict:
    first = groups[0]
    return {
        "kind": kind,
        "underlying": first["underlying"],
        "expiry": first["expiry"],
        "right": right,
        "label": label,
        "strikes": tuple(sorted({k for g in groups for k in g["strikes"]})),
        "contracts": first["contracts"],
        "legs": _merged_legs(*groups),
        "credit": credit,
    }


def _same_trade(a, b) -> bool:
    return (a["underlying"] == b["underlying"] and a["expiry"] == b["expiry"]
            and abs(_num(a["contracts"])) == abs(_num(b["contracts"])))


def combine_spreads(groups: list) -> list:
    """``groups`` with each pair of spreads that is one trade made one group:
    a butterfly, an iron condor or an iron butterfly, and each credit spread
    with its spare long leg made a backspread (module docstring). A group
    joins at most one other; backspreads are looked for first, then
    butterflies."""
    groups = _combine_backspreads(groups)
    spreads = [g for g in groups if g.get("kind") == "spread"]
    used: set = set()
    out = [g for g in groups if g.get("kind") != "spread"]

    def take(a, b, made):
        used.update((id(a), id(b)))
        out.append(made)

    for d in spreads:
        if d["credit"] is not False or id(d) in used:
            continue
        for c in spreads:
            if (c["credit"] is True and id(c) not in used and _same_trade(d, c)
                    and c["right"] == d["right"]
                    and c["short_strike"] == d["short_strike"]
                    and abs(c["long_strike"] - c["short_strike"])
                    == abs(d["long_strike"] - d["short_strike"])):
                take(d, c, _combined(
                    "butterfly", f"{_RIGHT_WORD[d['right']]} Butterfly",
                    d["right"], False, d, c))
                break
    for p in spreads:
        if p["credit"] is not True or p["right"] != "P" or id(p) in used:
            continue
        for c in spreads:
            if (c["credit"] is True and c["right"] == "C" and id(c) not in used
                    and _same_trade(p, c) and p["short_strike"] <= c["short_strike"]):
                iron_fly = p["short_strike"] == c["short_strike"]
                take(p, c, _combined(
                    "condor", "Iron Butterfly" if iron_fly else "Iron Condor",
                    None, True, p, c))
                break
    for d in spreads:
        if d["credit"] is not False or id(d) in used:
            continue
        for c in spreads:
            if (c["credit"] is True and id(c) not in used and _same_trade(d, c)
                    and c["right"] == d["right"] and _one_right_condor(d, c)):
                # long condor (longs outside) paid; short condor took in
                longs_out = min(d["long_strike"], c["long_strike"]) < min(
                    d["short_strike"], c["short_strike"])
                take(d, c, _combined(
                    "condor", f"{_RIGHT_WORD[d['right']]} Condor",
                    d["right"], not longs_out, d, c))
                break
    out.extend(g for g in spreads if id(g) not in used)
    return out


def _combine_backspreads(groups: list) -> list:
    """``groups`` with each credit spread and an equal number of spare
    contracts of its LONG leg made one ratio backspread."""
    out = list(groups)
    for spread in groups:
        if spread.get("kind") != "spread" or spread["credit"] is not True:
            continue
        long_symbol = spread["legs"][1].get("symbol")
        spare = next((g for g in out if g.get("kind") == "single"
                      and g["legs"][0].get("symbol") == long_symbol
                      and _num(g["contracts"]) == spread["contracts"]), None)
        if spare is None:
            continue
        made = _combined("backspread", f"{_RIGHT_WORD[spread['right']]} Backspread",
                         spread["right"], None, spread, spare)
        if net_entry(made) is None:
            continue                    # no opening price: credit or debit unknown
        made["credit"] = sum(_num(p.get("avg_price")) * _num(p.get("quantity"))
                             for p in made["legs"]) <= 0
        out = [g for g in out if g is not spread and g is not spare] + [made]
    return out


def _one_right_condor(a, b) -> bool:
    """Two spreads of one right that are one condor: equal wings, and the four
    strikes apart with the two short strikes side by side in the middle (long
    condor) or the two long strikes there (short condor)."""
    if abs(a["long_strike"] - a["short_strike"]) != abs(b["long_strike"] - b["short_strike"]):
        return False
    lo, hi = sorted((a, b), key=lambda g: min(g["strikes"]))
    if max(lo["strikes"]) >= min(hi["strikes"]):
        return False                    # touching (a butterfly) or overlapping
    inner = (max(lo["strikes"]), min(hi["strikes"]))
    sides = {lo["short_strike"] == inner[0], hi["short_strike"] == inner[1]}
    return len(sides) == 1


def _ordered(legs, shorts, longs) -> list:
    """``[(short index, long index, contracts)]`` for the held legs the
    account's orders name together, first to pair first. Read from the short
    legs' ``pairs`` (``[{"with", "contracts", "rank"}]``)."""
    at = {legs[i][0].get("symbol"): i for i in longs}
    found = [(pair["rank"], s, at[pair["with"]], pair["contracts"])
             for s in shorts for pair in legs[s][0].get("pairs") or ()
             if pair["with"] in at]
    return [row[1:] for row in sorted(found)]


def pair_options(options: list, combine: bool = False) -> list:
    """Pair one account's option positions into spreads and single options;
    with ``combine``, two spreads that are one trade are then made one group
    (:func:`combine_spreads`).

    ``options`` are position dicts (``symbol``, ``underlying``, ``quantity``,
    ``avg_price``, ``market_value``, ``day_pl``, ``total_pl``). Returns option
    GROUPS (see the module docstring), ordered by underlying, expiration, right
    and lowest strike. A position whose symbol is not an OCC symbol comes back
    as a single option with no strike, so it is still shown.
    """
    buckets: dict = {}
    unparsed: list = []
    for pos in options:
        occ = parse_option_symbol(pos.get("symbol"))
        if occ is None or not _num(pos.get("quantity")):
            unparsed.append(pos)
            continue
        key = (pos.get("underlying") or occ["root"], occ["expiry"], occ["right"])
        buckets.setdefault(key, []).append((pos, occ))

    groups: list = []
    for _key, legs in buckets.items():
        # Remaining contracts per leg, by its index in ``legs``.
        left = {i: abs(_num(p.get("quantity"))) for i, (p, _o) in enumerate(legs)}
        # Each leg's lots not yet given to a group (None: split by count).
        avail = {}
        for i, (p, _o) in enumerate(legs):
            lots = _lots_of(p)
            avail[i] = (None if lots is None
                        else [[abs(_num(lot.get("qty"))), lot] for lot in lots])
        shorts = [i for i, (p, _o) in enumerate(legs) if _num(p.get("quantity")) < 0]
        longs = [i for i, (p, _o) in enumerate(legs) if _num(p.get("quantity")) > 0]
        # (short, long) -> contracts, in the order the pairs were made.
        plan: dict = {}

        def pair_up(s, l_, most):
            n = min(left[s], left[l_], most)
            if n > 0:
                plan[(s, l_)] = plan.get((s, l_), 0.0) + n
                left[s] -= n
                left[l_] -= n

        for s, l_, contracts in _ordered(legs, shorts, longs):
            pair_up(s, l_, contracts - plan.get((s, l_), 0.0))
        pairs = sorted(
            ((abs(legs[s][1]["strike"] - legs[l_][1]["strike"]),
              legs[s][1]["strike"], legs[l_][1]["strike"], s, l_)
             for s in shorts for l_ in longs))
        for _dist, _ks, _kl, s, l_ in pairs:
            pair_up(s, l_, left[s])
        for (s, l_), n in plan.items():
            short_pos, occ_s = legs[s]
            long_pos, occ_l = legs[l_]
            taken_s, taken_l = _match(avail[s], avail[l_], n)
            groups.append(_spread(_part(short_pos, -n, taken_s), _part(long_pos, n, taken_l),
                                  n, occ_s, occ_l))
        for i, (pos, occ) in enumerate(legs):
            if left[i] > 0:
                sign = 1 if _num(pos.get("quantity")) > 0 else -1
                taken = None if avail[i] is None else _take(avail[i], left[i])
                groups.append(_single(_part(pos, sign * left[i], taken), occ))

    if combine:
        groups = combine_spreads(groups)
    groups.sort(key=lambda g: (g["underlying"] or "", g["expiry"], g["right"] or "",
                               min(g["strikes"])))
    for pos in unparsed:
        groups.append({"kind": "single", "underlying": pos.get("underlying") or pos.get("symbol"),
                       "expiry": None, "right": None, "label": "Option",
                       "strikes": (), "contracts": _num(pos.get("quantity")),
                       "legs": [pos], "credit": None})
    return groups


def group_positions(positions: list, combine=None) -> dict:
    """``{"shares": [...], "options": [option groups], "other": [...]}``.

    ``shares`` and ``other`` are the position dicts themselves (sorted by
    symbol); ``options`` is :func:`pair_options` over the account's options.
    ``combine`` (two spreads that are one trade become one group) is read from
    ``config/portfolio.toml [holdings] combine`` when not given, HERE and
    nowhere else: the Options table, the stop monitor and the progress reader
    each group the same positions and find a row by its index, so they must
    all group the same way.
    """
    if combine is None:
        combine = _portfolio_config.holdings_combine()
    shares, options, other = [], [], []
    for pos in positions or []:
        kind = pos.get("asset_type")
        if kind == "OPTION":
            options.append(pos)
        elif kind in SHARE_TYPES:
            shares.append(pos)
        else:
            other.append(pos)
    by_symbol = lambda p: p.get("symbol") or ""  # noqa: E731
    return {"shares": sorted(shares, key=by_symbol),
            "options": pair_options(options, combine=bool(combine)),
            "other": sorted(other, key=by_symbol)}


def net_entry(group: dict):
    """A combined group's opening price per share, as a magnitude: the legs'
    average prices times their contracts (bought less sold), over the group's
    contracts. None when a leg has no average price. The group's ``credit``
    flag says which way the money went."""
    contracts = abs(_num(group.get("contracts")))
    legs = group.get("legs") or []
    if not contracts or any(_parsed_finite(p.get("avg_price")) is None for p in legs):
        return None
    return abs(sum(_num(p.get("avg_price")) * _num(p.get("quantity")) for p in legs)) / contracts


def group_value(group: dict) -> dict:
    """An option group's summed ``market_value``, ``day_pl``, ``total_pl``, and
    its per-share ``entry`` and ``mark``.

    For a spread, ``entry`` is the net price it opened at (the credit taken, or
    the debit paid, from the legs' average prices) and ``mark`` is the net it
    is worth now from the legs' market values (for a credit spread, what it
    costs to buy back). Both are per share like a quote, and both are
    magnitudes: the group's ``credit`` flag says which way the money went. A
    backspread's ``mark`` alone is signed: below zero, closing it moves the
    money the other way (a credit one PAYS to close). For
    a single option they are its own average price and its mark per share.
    """
    legs = group.get("legs") or []
    mv = sum(_num(p.get("market_value")) for p in legs)
    day = sum(_num(p.get("day_pl")) for p in legs)
    total = sum(_num(p.get("total_pl")) for p in legs)
    contracts = abs(_num(group.get("contracts")))
    per = contracts * OPTION_MULTIPLIER
    if group.get("kind") in COMBINED_KINDS:
        entry = net_entry(group)
        mark = (abs(mv) / per) if per else None
        if per and group["kind"] == "backspread":
            mark = (-mv if group.get("credit") else mv) / per
    elif group.get("kind") == "spread":
        short, long_ = legs[0], legs[1]
        entry = _num(short.get("avg_price")) - _num(long_.get("avg_price"))
        if group.get("credit") is False:
            entry = -entry          # a debit spread's entry reads as what it cost
        mark = (abs(mv) / per) if per else None
    else:
        entry = _num(legs[0].get("avg_price")) if legs else None
        mark = (abs(mv) / per) if per else None
    return {"market_value": mv, "day_pl": day, "total_pl": total,
            "entry": entry, "mark": mark}
