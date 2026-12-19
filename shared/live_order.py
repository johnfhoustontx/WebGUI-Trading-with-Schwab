"""Turn a position's legs into the order JSON the Schwab Trader API takes.

Design: docs/plans/2026-11-05-live-order-to-thinkorswim-design.md.

PHASE 0 uses this for one thing: building orders for Schwab's ``previewOrder``,
which checks an order and places nothing. The phase exists to find out what
Schwab accepts, so the builder can write three shapes of the same order
(``VARIANTS``):

* ``open``: the opening limit order alone;
* ``target``: the opening order, which triggers a profit-target limit;
* ``bracket``: the opening order, which triggers a one-cancels-the-other pair, the
  profit target and a stop. This is the API's form of the paste script's
  "1st triggers OCO" (``webgui/pages/options/tos_order.py``).

The exits are priced off the opening order's LIMIT, using the paste script's
percentages (``config/tos_order.toml``). The script's ``TRG+100%`` prices off the
FILL, which only ThinkorSwim can do, so the operator chose the limit.

Legs use the app's canonical shape, the one ``tos_order`` and the trade ideas
read: ``{"kind": "call"|"put", "side": "long"|"short", "strike", "qty",
"expiration", "symbol"}``. ``symbol`` is the contract's Schwab symbol
(``SPXW  261106C05800000``), taken from the chain, never built here: the root
(SPX or SPXW, NDX or NDXP) depends on the series, and the chain knows it.

PURE: no network, no config read, no clock. Bad input raises ``ValueError``.
The one import past the standard library is ``shared.symbols``, whose ticker
allow-list a panel's legs (``read_spec``) must pass, as every other ticker does.
"""
import datetime as _dt
import math
import re

from shared import quotes as _quotes
from shared import symbols as _symbols

VARIANTS = ("open", "target", "bracket")

#: Schwab's option symbol: a 6-character root padded with spaces, YYMMDD, C or
#: P, and the strike times 1000 in 8 digits.
OPTION_SYMBOL_RE = re.compile(r"^[A-Z0-9 ]{6}\d{6}[CP]\d{8}$")

MAX_LEGS = 4
MAX_CONTRACTS = 1000


def _finite_positive(v):
    return (not isinstance(v, bool) and isinstance(v, (int, float))
            and math.isfinite(v) and v > 0)


def shape_legs(legs):
    """The legs, each with ``sign`` (+1 long, -1 short) and an int ``qty``,
    WITHOUT needing a Schwab symbol yet: what a structure, a side or a risk is
    read from. Raises ValueError on anything it cannot read."""
    return _read_legs(legs, need_symbol=False)


def check_legs(legs):
    """:func:`shape_legs`, and each leg must carry its Schwab ``symbol``: what
    an order is built from."""
    return _read_legs(legs, need_symbol=True)


def _read_legs(legs, *, need_symbol):
    if not isinstance(legs, (list, tuple)) or not 1 <= len(legs) <= MAX_LEGS:
        raise ValueError(f"an order takes 1 to {MAX_LEGS} legs")
    out = []
    for leg in legs:
        if not isinstance(leg, dict):
            raise ValueError("a leg must be a mapping")
        kind = str(leg.get("kind", "")).lower()
        side = str(leg.get("side", "")).lower()
        if kind not in ("call", "put"):
            raise ValueError(f"a leg's kind must be call or put, not {kind!r}")
        if side not in ("long", "short"):
            raise ValueError(f"a leg's side must be long or short, not {side!r}")
        qty = leg.get("qty", 1)
        if isinstance(qty, bool) or not isinstance(qty, int) or qty < 1:
            raise ValueError(f"a leg's qty must be a whole number of 1 or more, not {qty!r}")
        strike = leg.get("strike")
        if not _finite_positive(strike):
            raise ValueError(f"a leg's strike must be a positive number, not {strike!r}")
        symbol = leg.get("symbol")
        if need_symbol and (not isinstance(symbol, str) or not OPTION_SYMBOL_RE.match(symbol)):
            raise ValueError(f"a leg's symbol is not a Schwab option symbol: {symbol!r}")
        out.append({**leg, "kind": kind, "side": side, "qty": qty,
                    "sign": 1 if side == "long" else -1})
    return out


def _exp(leg):
    return str(leg.get("expiration"))[:10]


def complex_type(legs):
    """Schwab's ``complexOrderStrategyType`` for the legs, named the way the
    paste script names them (``tos_order._named``): ``NONE`` for one leg,
    ``VERTICAL``, ``STRADDLE``, ``STRANGLE``, ``CALENDAR``, ``DIAGONAL``,
    ``BUTTERFLY`` (equal wings, 1-2-1), ``CONDOR``, ``IRON_CONDOR`` (an iron
    butterfly is one with equal short strikes), or ``CUSTOM`` for anything else
    (a ratio, a backspread, a broken wing, a guts strangle)."""
    legs = shape_legs(legs)
    if len(legs) == 1:
        return "NONE"
    exps = {_exp(l) for l in legs}
    kinds = {l["kind"] for l in legs}
    unit = all(l["qty"] == 1 for l in legs)
    if len(legs) == 2 and unit:
        a, b = legs
        if len(kinds) == 1 and a["sign"] == -b["sign"]:
            if len(exps) == 1 and a["strike"] != b["strike"]:
                return "VERTICAL"
            if len(exps) == 2:
                return "CALENDAR" if a["strike"] == b["strike"] else "DIAGONAL"
        if kinds == {"call", "put"} and len(exps) == 1 and a["sign"] == b["sign"]:
            call, put = (a, b) if a["kind"] == "call" else (b, a)
            if call["strike"] == put["strike"]:
                return "STRADDLE"
            if call["strike"] > put["strike"]:
                return "STRANGLE"
        return "CUSTOM"
    if len(exps) != 1:
        return "CUSTOM"
    by_strike = sorted(legs, key=lambda l: l["strike"])
    ks = [l["strike"] for l in by_strike]
    if len(legs) == 3 and len(kinds) == 1 and len(set(ks)) == 3:
        q = [l["sign"] * l["qty"] for l in by_strike]
        s = q[0]
        if abs(s) == 1 and q == [s, -2 * s, s] and ks[1] - ks[0] == ks[2] - ks[1]:
            return "BUTTERFLY"
        return "CUSTOM"
    if len(legs) == 4 and unit and len(kinds) == 1 and len(set(ks)) == 4:
        q = [l["sign"] for l in by_strike]
        return "CONDOR" if q == [q[0], -q[0], -q[0], q[0]] else "CUSTOM"
    if len(legs) == 4 and unit and kinds == {"call", "put"} and len(exps) == 1:
        calls = sorted((l for l in legs if l["kind"] == "call"), key=lambda l: l["strike"])
        puts = sorted((l for l in legs if l["kind"] == "put"), key=lambda l: l["strike"])
        if len(calls) == 2 and len(puts) == 2:
            c_in, c_out = calls
            p_out, p_in = puts
            if (c_in["sign"] == -c_out["sign"] and p_in["sign"] == -p_out["sign"]
                    and c_in["sign"] == p_in["sign"]
                    and c_in["strike"] >= p_in["strike"]
                    and c_in["strike"] != c_out["strike"]
                    and p_in["strike"] != p_out["strike"]):
                return "IRON_CONDOR"
    return "CUSTOM"


def is_debit(legs):
    """True when opening the position PAYS, False when it is paid, read off the
    LEGS (never off the sign of a price), or None when the legs alone cannot
    say (a mixed CUSTOM position).

    The same answers as ``tos_order``'s side: ``+1`` there is a debit here."""
    legs = shape_legs(legs)
    ctype = complex_type(legs)
    if ctype in ("NONE", "STRADDLE", "STRANGLE"):
        return legs[0]["sign"] > 0
    if ctype in ("BUTTERFLY", "CONDOR"):
        return min(legs, key=lambda l: l["strike"])["sign"] > 0
    if ctype in ("CALENDAR", "DIAGONAL"):
        return max(legs, key=_exp)["sign"] > 0
    if ctype == "VERTICAL":
        long_l = next(l for l in legs if l["sign"] > 0)
        short_l = next(l for l in legs if l["sign"] < 0)
        lower_is_long = long_l["strike"] < short_l["strike"]
        return lower_is_long if long_l["kind"] == "call" else not lower_is_long
    if ctype == "IRON_CONDOR":
        inner_call = min((l for l in legs if l["kind"] == "call"), key=lambda l: l["strike"])
        return inner_call["sign"] > 0
    if all(l["sign"] > 0 for l in legs):
        return True
    if all(l["sign"] < 0 for l in legs):
        return False
    return None


# ── prices ──────────────────────────────────────────────────────────────────

def tick_for(price, root, ticks):
    """The price step for ``price`` on ``root`` (``SPY``, ``$SPX``), from the
    ``[ticks]`` table of ``config/live_orders.toml``."""
    penny = str(root or "").lstrip("$").upper() in set(ticks.get("penny") or ())
    if price < 3:
        return ticks["penny_under_3"] if penny else ticks["under_3"]
    return ticks["penny_from_3"] if penny else ticks["from_3"]


def round_to_tick(price, root, ticks):
    """``price`` on its step, never below one step. Rounded in whole cents so
    a float like 1.4999999 cannot print as 1.50 on one side and 1.49 on another."""
    if not _finite_positive(price):
        raise ValueError(f"a price must be a positive number, not {price!r}")
    step = tick_for(price, root, ticks)
    cents_step = max(1, round(step * 100))
    cents = round(round(price * 100) / cents_step) * cents_step
    return max(cents, cents_step) / 100


def exit_prices(limit, debit, pcts, root, ticks):
    """``(target, stop)`` per unit, from the opening LIMIT price and the
    paste script's percentages (``pcts`` is ``tos_order.settings()``'s
    ``debit`` or ``credit`` table).

    A debit's target is a rise and its stop a fall; a credit's target is a fall
    and its stop a rise."""
    if not _finite_positive(limit):
        raise ValueError(f"the limit must be a positive number, not {limit!r}")
    t = pcts["target_pct"] / 100
    s = pcts["stop_pct"] / 100
    if debit:
        target, stop = limit * (1 + t), limit * (1 - s)
    else:
        target, stop = limit * (1 - t), limit * (1 + s)
    return round_to_tick(target, root, ticks), round_to_tick(stop, root, ticks)


def _price_text(p):
    return f"{p:.2f}"


# ── the order ───────────────────────────────────────────────────────────────

def _instruction(sign, opening):
    buy = sign > 0 if opening else sign < 0
    return f"{'BUY' if buy else 'SELL'}_TO_{'OPEN' if opening else 'CLOSE'}"


def _leg_collection(legs, contracts, opening):
    return [{"instruction": _instruction(l["sign"], opening),
             "quantity": l["qty"] * contracts,
             "instrument": {"assetType": "OPTION", "symbol": l["symbol"]}}
            for l in legs]


def _priced(ctype, pays):
    """The order type of a limit order: a single leg is LIMIT, a spread names
    which way the money goes."""
    if ctype == "NONE":
        return "LIMIT"
    return "NET_DEBIT" if pays else "NET_CREDIT"


def _with_complex(order, ctype):
    if ctype != "NONE":
        order["complexOrderStrategyType"] = ctype
    return order


def schwab_order(legs, *, contracts, limit, variant="bracket", debit=None,
                 pcts=None, exit_tif="GTC", root="", ticks=None):
    """The order JSON for ``legs`` at ``contracts`` and the per-unit ``limit``.

    ``debit`` is required only when :func:`is_debit` cannot say. ``pcts`` and
    ``ticks`` are needed for the ``target`` and ``bracket`` variants. The
    opening order is DAY; the exits are ``exit_tif`` (``GTC`` or ``DAY``), as
    the paste script writes them."""
    if variant not in VARIANTS:
        raise ValueError(f"variant must be one of {VARIANTS}, not {variant!r}")
    if isinstance(contracts, bool) or not isinstance(contracts, int) \
            or not 1 <= contracts <= MAX_CONTRACTS:
        raise ValueError(f"contracts must be a whole number from 1 to {MAX_CONTRACTS}")
    if exit_tif not in ("GTC", "DAY"):
        raise ValueError(f"exit_tif must be GTC or DAY, not {exit_tif!r}")
    legs = check_legs(legs)
    ctype = complex_type(legs)
    side = is_debit(legs)
    if side is None:
        if debit is None:
            raise ValueError("these legs both buy and sell: say whether it opens for a debit")
        side = bool(debit)
    elif debit is not None and bool(debit) != side:
        raise ValueError("debit= contradicts what the legs say")
    if ticks is None:
        raise ValueError("ticks are required to put the limit on its price step")
    limit = round_to_tick(limit, root, ticks)

    opening = _with_complex({
        "orderStrategyType": "SINGLE",
        "orderType": _priced(ctype, side),
        "price": _price_text(limit),
        "duration": "DAY",
        "session": "NORMAL",
        "orderLegCollection": _leg_collection(legs, contracts, opening=True),
    }, ctype)
    if variant == "open":
        return opening

    if pcts is None:
        raise ValueError("pcts are required for the exits")
    target, stop = exit_prices(limit, side, pcts, root, ticks)
    duration = "GOOD_TILL_CANCEL" if exit_tif == "GTC" else "DAY"
    closing_legs = _leg_collection(legs, contracts, opening=False)
    # Closing a debit position is paid a credit, and the other way round.
    target_order = _with_complex({
        "orderStrategyType": "SINGLE",
        "orderType": _priced(ctype, not side),
        "price": _price_text(target),
        "duration": duration,
        "session": "NORMAL",
        "orderLegCollection": closing_legs,
    }, ctype)
    if variant == "target":
        children = [target_order]
    else:
        stop_order = _with_complex({
            "orderStrategyType": "SINGLE",
            "orderType": "STOP",
            "stopPrice": _price_text(stop),
            "duration": duration,
            "session": "NORMAL",
            "orderLegCollection": [dict(l) for l in closing_legs],
        }, ctype)
        children = [{"orderStrategyType": "OCO",
                     "childOrderStrategies": [target_order, stop_order]}]
    return {**opening, "orderStrategyType": "TRIGGER",
            "childOrderStrategies": children}


# ── Phase 1: what a ticket may send, and its size ───────────────────────────

#: The structures a ticket sends (Phase 1: the first three; Phase 2: the rest).
#: Anything holding shares (a covered call, a collar) is not sent from here.
SENDABLE_TYPES = ("NONE", "VERTICAL", "IRON_CONDOR", "STRADDLE", "STRANGLE",
                  "BUTTERFLY", "CONDOR", "CALENDAR", "DIAGONAL", "CUSTOM")

MULT = 100


def exit_variant(legs, attach=True):
    """The exits an order of these legs carries.

    Since 2026-12-19 a ticket sends the opening order ALONE (``attach`` False,
    ``config/live_orders.toml attach_exits``): the operator enters the exits
    by hand once it fills, from ThinkorSwim text priced off the fill.

    With ``attach``: measured in Phase 0 (2026-11-05), Schwab's API takes a
    STOP on a single option but refuses one on any spread (400 "Stop price must
    be populated only for stop orders."), in every form tried. So a single
    option sends the full ``bracket`` and a spread sends the opening order and
    its ``target``."""
    if not attach:
        return "open"
    return "bracket" if complex_type(legs) == "NONE" else "target"


def _value_at(legs, price):
    """The legs' value per unit at expiry with the underlying at ``price``."""
    total = 0.0
    for l in legs:
        intrinsic = max(0.0, price - l["strike"]) if l["kind"] == "call" \
            else max(0.0, l["strike"] - price)
        total += l["sign"] * l["qty"] * intrinsic
    return total


def check_expiries(legs):
    """Raise ValueError unless every short leg is covered by a long leg of the
    same kind that expires later. One expiry always passes.

    A position whose short leg outlives its long one (a reverse calendar) has a
    loss nothing here can bound, so it is never sent."""
    legs = shape_legs(legs)
    if len({_exp(l) for l in legs}) == 1:
        return
    if complex_type(legs) not in ("CALENDAR", "DIAGONAL"):
        raise ValueError("a position over two expiries is sent only as a calendar or a diagonal")
    long_l = next(l for l in legs if l["sign"] > 0)
    short_l = next(l for l in legs if l["sign"] < 0)
    if _exp(long_l) <= _exp(short_l):
        raise ValueError("the sold leg outlives the bought one, so its loss has no bound")


def max_loss_per_contract(legs, limit, debit):
    """The most one unit can lose at expiry, in dollars, opened at ``limit``
    (per share, positive), or None when the loss has no bound (more calls
    sold than bought).

    Read off the payoff at every strike and at zero, the way
    ``trade_idea.economics`` reads it, never off a row's own ``max_loss``.

    A calendar or a diagonal is read at the NEAR expiry with the far leg
    counted at its intrinsic value alone: the far leg is worth at least that
    (a deep in-the-money European put can trade a little under it), so the
    figure is a ceiling on the loss, and for a calendar it is the debit."""
    legs = shape_legs(legs)
    if not _finite_positive(limit):
        raise ValueError(f"the limit must be a positive number, not {limit!r}")
    check_expiries(legs)
    if sum(l["sign"] * l["qty"] for l in legs if l["kind"] == "call") < 0:
        return None
    entry = -limit if debit else limit
    points = [0.0] + [l["strike"] for l in legs]
    worst = min(_value_at(legs, p) + entry for p in points)
    return round(max(0.0, -worst) * MULT, 2)


def default_contracts(risk_per_contract, budget, ceiling):
    """The Contracts box's opening size: the most contracts whose max loss is at
    most ``budget``, and 1 when a single contract risks more (the operator's
    rule, 2026-11-05). Never above ``ceiling``; 1 when the risk is unknown."""
    if not _finite_positive(risk_per_contract) or not _finite_positive(budget):
        return 1
    n = int(budget // risk_per_contract)
    return max(1, min(n, int(ceiling)))


def max_profit_per_contract(legs, limit, debit):
    """The most one unit can make at expiry, in dollars, or None when the gain
    has no bound (more calls bought than sold) or cannot be read off expiry
    values (a calendar or a diagonal: it depends on the far leg's volatility)."""
    legs = shape_legs(legs)
    if not _finite_positive(limit):
        raise ValueError(f"the limit must be a positive number, not {limit!r}")
    if len({_exp(l) for l in legs}) != 1:
        return None
    if sum(l["sign"] * l["qty"] for l in legs if l["kind"] == "call") > 0:
        return None
    entry = -limit if debit else limit
    points = [0.0] + [l["strike"] for l in legs]
    best = max(_value_at(legs, p) + entry for p in points)
    return round(max(0.0, best) * MULT, 2)


# ── the names both tiers share (Phase 1) ─────────────────────────────────────

#: ``bus_client.request(DOMAIN, ...)`` writes ``cmd:live_order``.
DOMAIN = "live_order"
STREAM = "cmd:" + DOMAIN
#: A ticket's id: the page makes it, so it knows which view to watch.
TICKET_ID_RE = re.compile(r"^[0-9a-f]{32}$")
#: A Paper Ledger row's id (``idea_ledger.build_row``: 8 hex characters).
TRADE_ID_RE = re.compile(r"^[0-9A-Za-z-]{1,40}$")


def ticket_key(ticket_id):
    """The cache view one ticket is published to. It holds the account's ALIAS,
    never a number or a hash."""
    if not isinstance(ticket_id, str) or not TICKET_ID_RE.match(ticket_id):
        raise ValueError("not a ticket id")
    return f"cache:live_order:ticket:{ticket_id}"


#: The day's sent orders (Phase 3): alias, structure, size, limit and Schwab's
#: status per ticket. Never a number or a hash.
TODAY_KEY = "cache:live_order:today"

#: Schwab order statuses after which nothing more happens to the order.
FINAL_ORDER_STATUSES = frozenset({"FILLED", "CANCELED", "REJECTED", "EXPIRED", "REPLACED"})


def order_is_final(order_status) -> bool:
    """Whether Schwab's status says the order is done (filled, cancelled, ...)."""
    return isinstance(order_status, str) and order_status.upper() in FINAL_ORDER_STATUSES


#: The day's FILLED tickets (2026-12-19): what each opened at, so a page can
#: offer the ThinkorSwim exit orders priced from the fill. Alias only, never a
#: number or a hash.
FILLS_KEY = "cache:live_order:fills"


def fill_price(order):
    """``(price, source)`` for a filled order of Schwab's: the net price per
    unit (per share, positive), worked out from its executions, and
    ``"fill"``; or the order's own limit and ``"limit"`` when the executions
    cannot be read; or ``(None, None)``. PURE.

    Schwab states no net price for a spread's fill: each execution leg carries
    its own price and quantity, matched to its order leg by ``legId``. A buy
    pays and a sell is paid, so the net is the bought legs less the sold ones,
    divided by the units filled (``filledQuantity``, the order's ``quantity``
    when it does not say)."""
    if not isinstance(order, dict):
        return None, None
    signs = {}
    for leg in order.get("orderLegCollection") or ():
        if isinstance(leg, dict) and leg.get("legId") is not None:
            what = str(leg.get("instruction") or "").upper()
            if what.startswith("BUY"):
                signs[leg["legId"]] = 1
            elif what.startswith("SELL"):
                signs[leg["legId"]] = -1
    units = order.get("filledQuantity") or order.get("quantity")
    net, seen = 0.0, False
    try:
        units = float(units)
        for act in order.get("orderActivityCollection") or ():
            if not isinstance(act, dict) or str(act.get("activityType") or "").upper() != "EXECUTION":
                continue
            for ex in act.get("executionLegs") or ():
                sign = signs.get(ex.get("legId")) if isinstance(ex, dict) else None
                price, qty = float(ex.get("price")), float(ex.get("quantity"))
                if sign is None or not math.isfinite(price) or not math.isfinite(qty) \
                        or price < 0 or qty <= 0:
                    raise ValueError("an execution leg cannot be read")
                net += sign * price * qty
                seen = True
    except (TypeError, ValueError, AttributeError):
        seen = False
    if seen and math.isfinite(units) and units > 0 and abs(net / units) >= 0.005:
        return round(abs(net / units), 4), "fill"
    try:
        limit = float(order.get("price"))
    except (TypeError, ValueError):
        return None, None
    return (limit, "limit") if math.isfinite(limit) and limit > 0 else (None, None)


def offers_cancel(ticket_status, order_status) -> bool:
    """Whether a page offers Cancel for a ticket: it was sent and Schwab has not
    said the order is done. The service asks Schwab again before it cancels."""
    return ticket_status == "sent" and not order_is_final(order_status)


def quote_key(trade_id):
    """The cache view a live quote is published to: a Ledger idea's trade id,
    or the page's own 32-hex quote id for legs taken from a detail panel."""
    if not isinstance(trade_id, str) or not TRADE_ID_RE.match(trade_id):
        raise ValueError("not a trade id")
    return f"cache:live_order:quote:{trade_id}"


# ── reading Schwab's answers (pure) ──────────────────────────────────────────

#: Keys of Schwab's answers that name an account. ``previewOrder`` echoes the
#: FULL account number (``orderStrategy.accountNumber``, found 2026-11-05), so
#: every answer is scrubbed before it is printed, stored or cached.
ACCOUNT_KEYS = frozenset({"accountNumber", "accountId", "hashValue",
                          "accountHash", "account_hash"})


def scrub(value):
    """``value`` with every account-naming key's value cut to its last 4."""
    if isinstance(value, dict):
        return {k: (("…" + str(v)[-4:]) if k in ACCOUNT_KEYS and v is not None
                    else scrub(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [scrub(v) for v in value]
    return value


def preview_verdict(status, answer):
    """``(verdict, messages)`` from the proxy's preview answer
    (``{"schwab": ..., "error": ...}``). ``verdict`` is ``accepted``,
    ``rejected`` or ``error <status>``."""
    schwab = (answer or {}).get("schwab") if isinstance(answer, dict) else None
    result = (schwab or {}).get("orderValidationResult") if isinstance(schwab, dict) else None
    messages = []
    if isinstance(result, dict):
        for kind in ("rejects", "reviews", "warns", "alerts"):
            for item in result.get(kind) or ():
                text = item.get("message") or item.get("activityMessage") \
                    if isinstance(item, dict) else str(item)
                messages.append(f"{kind[:-1]}: {text}")
    if status not in (200, 201):
        err = (answer or {}).get("error") or (answer or {}).get("detail") \
            if isinstance(answer, dict) else answer
        if not messages and err:
            messages.append(str(err)[:300])
        return f"error {status}", messages
    if isinstance(result, dict) and result.get("rejects"):
        return "rejected", messages
    return "accepted", messages


def contract_mid(contract):
    """A chain contract's mid, or None with no two-sided market (a zero bid
    is none here: an order is never priced off a one-sided quote)."""
    return _quotes.contract_mid(contract)


def find_contract(chain, kind, expiration, strike):
    """The chain's contract for one leg (``kind`` call or put, ``expiration``
    YYYY-MM-DD, ``strike``), or None. Read from Schwab's ``callExpDateMap`` /
    ``putExpDateMap``, whose keys are ``"2026-11-06:1"`` and ``"5800.0"``."""
    if not isinstance(chain, dict) or kind not in ("call", "put"):
        return None
    side = chain.get("callExpDateMap" if kind == "call" else "putExpDateMap") or {}
    exp = str(expiration)[:10]
    for key, strikes in side.items():
        if str(key).split(":", 1)[0] != exp or not isinstance(strikes, dict):
            continue
        for strike_text, contracts in strikes.items():
            try:
                k = float(strike_text)
            except (TypeError, ValueError):
                continue
            if abs(k - float(strike)) < 1e-6 and contracts:
                return contracts[0] if isinstance(contracts[0], dict) else None
    return None


def net_mid(legs, mids):
    """``(price, debit)`` for opening the legs at their ``mids`` (one per leg,
    per share): the positive net price and whether it is paid. None when any
    mid is missing or the mids net to less than a cent."""
    if len(mids) != len(legs) or any(m is None for m in mids):
        return None
    legs = shape_legs(legs)
    net = sum(l["sign"] * l["qty"] * m for l, m in zip(legs, mids))
    if abs(net) < 0.01:
        return None
    return abs(net), net > 0


# ── legs from a trade's detail panel (Phase 2) ───────────────────────────────

#: The most characters of a panel's label the views carry.
LABEL_MAX = 60
_LABEL_RE = re.compile(r"[^A-Za-z0-9 $./,:()+-]")


def merge_legs(legs):
    """``(legs, lots)``: legs with the same contract and side summed into one,
    and every quantity divided by their common factor ``lots``. A butterfly
    held as two middle legs is the 1-2-1 Schwab takes, and a vertical three
    deep is one vertical (``lots`` 3)."""
    merged = {}
    for leg in legs:
        k = (leg["kind"], leg["side"], float(leg["strike"]), _exp(leg))
        if k in merged:
            merged[k] = {**merged[k], "qty": merged[k]["qty"] + leg["qty"]}
        else:
            merged[k] = dict(leg)
    out = list(merged.values())
    g = math.gcd(*(l["qty"] for l in out))
    return [{**l, "qty": l["qty"] // g} for l in out], g


def read_spec(spec, today):
    """A detail panel's trade, checked: ``{symbol, legs, label, price}``, with
    the legs merged (:func:`merge_legs`) and ``price`` the per-unit price the
    panel showed (None when it showed none). Raises ValueError with a reason
    the page can show. ``today`` is the Central date.

    This is what a ticket opened from any panel sends, so the service checks it
    here as strictly as an idea it read itself: the ticker against the one
    allow-list, each leg's kind, side, strike, quantity and expiry, a structure
    it may send, and expiries that bound the loss."""
    if not isinstance(spec, dict):
        raise ValueError("the trade cannot be read")
    symbol = _symbols.clean_symbol(spec.get("symbol"))
    # A future is on the allow-list for the gamma pages only: Schwab takes no
    # futures-option orders, so a ticket for one is never read.
    if symbol is None or symbol.startswith("/"):
        raise ValueError("the ticker cannot be read")
    raw = spec.get("legs")
    if not isinstance(raw, list) or not 1 <= len(raw) <= 2 * MAX_LEGS:
        raise ValueError(f"an order takes 1 to {MAX_LEGS} legs")
    legs = []
    for leg in raw:
        if not isinstance(leg, dict):
            raise ValueError("a leg cannot be read")
        qty = leg.get("qty", 1)
        if isinstance(qty, float) and qty.is_integer():
            qty = int(qty)
        try:
            exp = _dt.date.fromisoformat(str(leg.get("expiration") or "")[:10])
        except ValueError:
            raise ValueError("a leg's expiry cannot be read") from None
        if exp < today:
            raise ValueError("a leg has expired")
        legs.append({"kind": str(leg.get("kind", "")).lower(),
                     "side": str(leg.get("side", "")).lower(),
                     "strike": leg.get("strike"), "qty": qty,
                     "expiration": exp.isoformat()})
    if len(legs) > MAX_LEGS:                  # two halves of one leg may merge
        legs, _lots = merge_legs([dict(l, sign=0) for l in _read_many(legs)])
    else:
        legs, _lots = merge_legs(shape_legs(legs))
    legs = [{k: l[k] for k in ("kind", "side", "strike", "qty", "expiration")}
            for l in shape_legs(legs)]
    if complex_type(legs) not in SENDABLE_TYPES:
        raise ValueError("this structure is not sent from here")
    check_expiries(legs)
    if sum((1 if l["side"] == "long" else -1) * l["qty"]
           for l in legs if l["kind"] == "call") < 0:
        raise ValueError("more calls are sold than bought, so the loss has no limit")
    price = spec.get("price")
    if not _finite_positive(price):
        price = None
    label = _LABEL_RE.sub("", str(spec.get("label") or symbol))[:LABEL_MAX].strip() or symbol
    return {"symbol": symbol, "legs": legs, "label": label, "price": price}


def _read_many(legs):
    """:func:`shape_legs` for a list longer than one order takes (before merging)."""
    out = []
    for i in range(0, len(legs), MAX_LEGS):
        out.extend(shape_legs(legs[i:i + MAX_LEGS]))
    return out
