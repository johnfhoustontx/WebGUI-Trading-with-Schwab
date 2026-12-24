"""A notice when an open option trade in a Schwab account nears its stop.

The Portfolio service already holds every account's positions in memory and
re-values each option leg at Schwab's MARK as the option stream ticks
(``scheduler`` + ``src.live.apply_option_tick``). This module reads that model
every ``[stop_alerts] interval_sec`` in the regular session and sends ONE push
when a trade's mark is close to its stop and ONE when it is through it.

Rules it keeps:

* **It only tells.** Nothing here places, replaces or cancels an order. The
  marks are the ones the page shows; the one proxy request made here is a READ
  of an account's orders.
* **A trade is what the Holdings tab shows as one option row**
  (``src.grouping``): a vertical spread is ONE trade priced as a spread, an
  unpaired leg is a single option. An iron condor is its two spreads.
* **The stop is the working stop order at Schwab** (``stop = "schwab"``, as
  shipped): each watched account's orders are READ through the proxy every
  ``orders_sec`` (``GET /orders/{hash}``, never a write), and a live order
  carrying a stop whose legs are exactly a trade's contracts is that trade's
  stop. A trailing order's live level is its ``activationPrice``; one that
  states no level is followed from its own offset and the best mark seen,
  which is an estimate. A trade with no such order is
  judged against ``fallback``, a computed stop (the opening price moved by
  ``config/tos_order.toml``'s percentages, fixed or trailing), or not at all
  with ``fallback = "none"``. While
  the orders cannot be read, no trade is judged: unknown is not "no stop".
* **A filled order ends the trade.** The positions are read every two minutes,
  so a trade that was sold stays listed for a while. A closing order that
  filled since they were read says so: the trade is judged no more (never on
  the computed stop), and when the order was a stop, one notice says it filled.
* **Outside the session nothing is judged**, but the orders are still read, at
  ``[refresh] offhours_sec``, so the page keeps showing Schwab's stop.
* **No reading is not a breach.** A leg with no market value, or a trade whose
  mark comes out at zero or below, has no mark: its timers reset and nothing
  is sent.
* **Once each, per trade, per session.** A notice goes out after the condition
  has held for ``confirm_sec``; what was sent is kept on disk, so a restart or
  a promote does not send it again. A trade that goes straight through its stop
  gets the "through" notice only.
* An account is the alias ``compute`` gave it. Its hash is used for the order
  read and kept in this process's memory only: never in the memory file, a
  cache view, a log line or a notice.

The decisions are pure and unit-tested; ``cycle`` is the one function with I/O.
"""
import datetime as _dt
import html
import json
import logging
import threading
import time

from repo_paths import PORTFOLIO_ANALYZER
from services import _degrade
from services.portfolio_svc import compute  # noqa: F401  (puts portfolio-analyzer on sys.path)
from shared import market_calendar as _mc
from shared import portfolio_config, tos_order_config
from shared.numeric import parsed_finite as _num

from src import grouping  # noqa: E402

log = logging.getLogger(__name__)

CATEGORY = "portfolio_stop"
_DISCORD_AMBER = 0xD68910
_DISCORD_RED = 0xC0392B

#: Memory of a trade not seen for this many days is dropped.
FORGET_DAYS = 5

#: An order in one of these states is finished: it is no working stop.
DEAD_STATUSES = frozenset({"FILLED", "CANCELED", "REJECTED", "EXPIRED", "REPLACED"})
#: An order in this state waits for its opening order to fill: not live yet.
WAITING_STATUSES = frozenset({"AWAITING_PARENT_ORDER"})
#: The orders read is trusted for this many times ``orders_sec``; past that the
#: stops are unknown and no trade is judged.
ORDERS_STALE_FACTOR = 5
ORDERS_TIMEOUT_SEC = 20
#: A fill this long before the positions were read may still be missing from
#: them (two clocks, and Schwab's own delay).
FILL_GRACE_SEC = 30

_IO_LOCK = threading.Lock()


def memory_path():
    """Where what was sent, and each trade's best mark, are kept (gitignored)."""
    return PORTFOLIO_ANALYZER / "data" / "stop_alerts.json"


# ── the trades ───────────────────────────────────────────────────────────────

def _px(value) -> str:
    return f"{value:.2f}"


def now_words(side, mark) -> str:
    """Where the trade stands, for a reader. A backspread's mark can be below
    zero: closing it then moves the money the other way."""
    if mark < 0:
        return (f"Now pays {_px(-mark)} to close" if side == "credit"
                else f"Now costs {_px(-mark)} to close")
    return f"Now {_px(mark)} {'to buy back' if side == 'credit' else 'to sell'}"


def _trade(account, group):
    """One option group as a watched trade, or None when it cannot be watched
    (no expiration, no opening price). ``mark`` is None when it has no usable
    reading. Zero or below is no reading, except for a backspread, which can
    really be worth that."""
    if not group.get("expiry") or not group.get("strikes"):
        return None
    legs = group.get("legs") or []
    contracts = abs(_num(group.get("contracts")) or 0.0)
    if not legs or not contracts:
        return None
    if group.get("kind") in grouping.COMBINED_KINDS:
        # A butterfly, a condor or a backspread: one trade, priced as its net.
        side = "credit" if group.get("credit") else "debit"
        entry = grouping.net_entry(group)
    elif group.get("kind") == "spread":
        side = "credit" if group.get("credit") else "debit"
        short, long_ = _num(legs[0].get("avg_price")), _num(legs[1].get("avg_price"))
        if short is None or long_ is None:
            return None
        entry = short - long_ if side == "credit" else long_ - short
    else:
        side = "credit" if (_num(group.get("contracts")) or 0.0) < 0 else "debit"
        entry = _num(legs[0].get("avg_price"))
        entry = None if entry is None else abs(entry)
    if entry is None or not entry > 0:
        return None

    # The mark, signed by which way the money went: a credit trade is worth
    # what it costs to buy back, a debit trade what it would sell for.
    values = [_num(leg.get("market_value")) for leg in legs]
    mark = None
    if all(v is not None for v in values):
        per_share = sum(values) / (contracts * grouping.OPTION_MULTIPLIER)
        mark = -per_share if side == "credit" else per_share
        if not mark > 0 and group.get("kind") != "backspread":
            mark = None

    parts = []
    for leg, value in zip(legs, values):
        occ = grouping.parse_option_symbol(leg.get("symbol")) or {}
        # Per contract of THIS leg: a butterfly's body is twice the trade's.
        held = abs(_num(leg.get("quantity")) or 0.0) or contracts
        leg_mark = None if value is None else abs(value) / (
            held * grouping.OPTION_MULTIPLIER)
        parts.append({"short": (_num(leg.get("quantity")) or 0.0) < 0,
                      "right": occ.get("right"), "strike": occ.get("strike"),
                      "mark": leg_mark if leg_mark else None})

    strikes = "/".join(_px(k) for k in (
        (group["short_strike"], group["long_strike"])
        if group.get("kind") == "spread" else group["strikes"]))
    key = "|".join((str(account), str(group.get("underlying")), group["expiry"],
                    str(group.get("right")), group.get("kind") or "", side, strikes))
    return {"key": key, "account": account, "underlying": group.get("underlying"),
            "symbols": tuple(sorted(str(leg.get("symbol")) for leg in legs)),
            "expiry": group["expiry"], "label": group.get("label") or "Option",
            "strikes": strikes, "contracts": contracts, "side": side,
            "entry": entry, "mark": mark, "legs": parts}


def watched_trades(accounts, skip_words, today) -> list:
    """Every open option trade in ``accounts`` (``[{"label", "positions"}]``)
    that is watched: not in an account ``skip_words`` names, not expired."""
    out = []
    for acct in accounts or []:
        label = acct.get("label")
        if portfolio_config.goes_last(label, skip_words):
            continue
        for group in grouping.group_positions(acct.get("positions")).get("options") or []:
            trade = _trade(label, group)
            if trade is not None and trade["expiry"] >= today:
                out.append(trade)
    return out


# ── the stop ─────────────────────────────────────────────────────────────────

def working_stops(orders) -> list:
    """The live stop orders in Schwab's order list, children included:
    ``[{"symbols", "price", "trail", "contracts"}]``. PURE.

    ``symbols`` are the order's contracts, sorted. ``contracts`` is how many it
    would close (the order's quantity, else its largest leg; None when it says
    neither). ``price`` is its
    ``stopPrice`` (a trailing order's ``activationPrice``) when it states one
    above zero. ``trail`` is ``{"unit":
    "percent" | "value", "offset"}`` for a trailing order. An order that is
    finished (:data:`DEAD_STATUSES`), is not a stop, or states neither a price
    nor a usable trail, is left out. So is a stop that is not live yet: one
    waiting on its parent (:data:`WAITING_STATUSES`), and anything under an
    opening (``TRIGGER``) order that has not filled, which is how the exits of
    a lot still being bought are nested. Adding to a position must not lend the
    contracts already held a stop that does not exist yet.
    """
    out = []

    def walk(order):
        if not isinstance(order, dict):
            return
        state = str(order.get("status") or "").upper()
        if str(order.get("orderStrategyType") or "").upper() != "TRIGGER" \
                or state == "FILLED":
            for child in order.get("childOrderStrategies") or ():
                walk(child)
        if state in DEAD_STATUSES or state in WAITING_STATUSES:
            return
        kind = str(order.get("orderType") or "").upper()
        price = _positive(order.get("stopPrice"))
        if "TRAILING" in kind:
            # Where the trail stands now; Schwab sends no stopPrice with it.
            price = _positive(order.get("activationPrice")) or price
        if "STOP" not in kind and price is None:
            return
        symbols = tuple(sorted(
            str((leg.get("instrument") or {}).get("symbol"))
            for leg in order.get("orderLegCollection") or () if isinstance(leg, dict)))
        if not symbols:
            return
        trail = None
        offset = _num(order.get("stopPriceOffset"))
        if "TRAILING" in kind and offset is not None and offset > 0:
            unit = str(order.get("stopPriceLinkType") or "").upper()
            if unit in ("PERCENT", "VALUE"):
                trail = {"unit": unit.lower(), "offset": offset}
        if price is None and trail is None:
            return
        sizes = [_positive(leg.get("quantity"))
                 for leg in order.get("orderLegCollection") or () if isinstance(leg, dict)]
        contracts = _positive(order.get("quantity")) or max(
            (q for q in sizes if q is not None), default=None)
        out.append({"symbols": symbols, "price": price, "trail": trail,
                    "contracts": contracts})

    for order in orders if isinstance(orders, list) else ():
        walk(order)
    return out


#: Order types that close at a price: a take-profit, in any of Schwab's names.
LIMIT_TYPES = frozenset({"LIMIT", "NET_CREDIT", "NET_DEBIT", "NET_ZERO"})


def working_limits(orders) -> list:
    """The live closing LIMIT orders in Schwab's order list, children included:
    ``[{"symbols", "price"}]``. PURE.

    A take-profit, the other half of a trade's exits (2026-12-19). Every leg
    must close (``..._TO_CLOSE``), so an order adding to a position is none.
    Left out, as in :func:`working_stops`: a finished order, one waiting on
    its parent, and anything under an opening order that has not filled.
    """
    out = []

    def walk(order):
        if not isinstance(order, dict):
            return
        state = str(order.get("status") or "").upper()
        if str(order.get("orderStrategyType") or "").upper() != "TRIGGER" \
                or state == "FILLED":
            for child in order.get("childOrderStrategies") or ():
                walk(child)
        if state in DEAD_STATUSES or state in WAITING_STATUSES:
            return
        if str(order.get("orderType") or "").upper() not in LIMIT_TYPES:
            return
        legs = [leg for leg in order.get("orderLegCollection") or () if isinstance(leg, dict)]
        if not legs or not all(str(leg.get("instruction") or "").upper().endswith("_TO_CLOSE")
                               for leg in legs):
            return
        symbols = tuple(sorted(str((leg.get("instrument") or {}).get("symbol"))
                               for leg in legs))
        out.append({"symbols": symbols, "price": _positive(order.get("price"))})

    for order in orders if isinstance(orders, list) else ():
        walk(order)
    return out


def closing_fills(orders) -> list:
    """The FILLED orders in Schwab's order list that closed contracts, children
    included: ``[{"symbols", "contracts", "at", "stop"}]``. PURE.

    ``symbols`` are the contracts it closed, sorted (a roll's opening legs are
    not among them), ``contracts`` how many of the trade it filled (None when
    it does not say), ``at`` the epoch second it filled, ``stop`` whether it
    was a stop order. An order with no readable fill time is left out: it could
    be about an earlier trade in the same contracts.
    """
    out = []

    def walk(order):
        if not isinstance(order, dict):
            return
        for child in order.get("childOrderStrategies") or ():
            walk(child)
        at = _epoch(order.get("closeTime"))
        symbols = tuple(sorted(
            str((leg.get("instrument") or {}).get("symbol"))
            for leg in order.get("orderLegCollection") or () if isinstance(leg, dict)
            and str(leg.get("instruction") or "").upper().endswith("_TO_CLOSE")))
        if str(order.get("status") or "").upper() == "FILLED" and symbols and at is not None:
            out.append({"symbols": symbols, "at": at,
                        "contracts": _positive(order.get("filledQuantity"))
                        or _positive(order.get("quantity")),
                        "stop": "STOP" in str(order.get("orderType") or "").upper()})

    for order in orders if isinstance(orders, list) else ():
        walk(order)
    return out


def ordered_pairs(orders) -> list:
    """The option legs Schwab's orders name TOGETHER, children included:
    ``[{"symbols": (a, b), "contracts"}]``, the first to pair first. PURE.

    The working closing orders come first (a target and a stop on one spread
    are one pair), then the filled opening orders, newest first, one pair's
    fills added up. An order of more than two legs is split by expiration and
    right, so a condor is its two spreads; a side with anything but one leg
    bought and one sold, in equal numbers, names no pair.
    """
    working, opened = {}, {}

    def walk(order):
        if not isinstance(order, dict):
            return
        for child in order.get("childOrderStrategies") or ():
            walk(child)
        state = str(order.get("status") or "").upper()
        if state and state not in DEAD_STATUSES:
            for symbols, contracts in _leg_pairs(order, "_TO_CLOSE"):
                working[symbols] = max(contracts, working.get(symbols, 0.0))
        elif state == "FILLED":
            at = _epoch(order.get("closeTime"))
            for symbols, contracts in _leg_pairs(order, "_TO_OPEN") if at else ():
                was_at, was = opened.get(symbols, (0.0, 0.0))
                opened[symbols] = (max(at, was_at), was + contracts)

    for order in orders if isinstance(orders, list) else ():
        walk(order)
    newest = sorted(opened.items(), key=lambda kv: -kv[1][0])
    return ([{"symbols": s, "contracts": n} for s, n in working.items()]
            + [{"symbols": s, "contracts": n} for s, (_at, n) in newest])


def _leg_pairs(order, action) -> list:
    """``[((a, b), contracts)]``: ``order``'s legs whose instruction ends in
    ``action``, one bought with one sold of the same expiration and right."""
    sides = {}
    for leg in order.get("orderLegCollection") or ():
        if not isinstance(leg, dict):
            continue
        symbol = (leg.get("instrument") or {}).get("symbol")
        occ = grouping.parse_option_symbol(symbol)
        what = str(leg.get("instruction") or "").upper()
        if occ and what.endswith(action):
            sides.setdefault((occ["root"], occ["expiry"], occ["right"]), []).append(
                (symbol, what.split("_")[0], _positive(leg.get("quantity"))))
    return [(tuple(sorted((a[0], b[0]))), a[2])
            for a, b in (legs for legs in sides.values() if len(legs) == 2)
            if a[1] != b[1] and a[2] is not None and a[2] == b[2]]


def with_pairs(model, pairs_of) -> dict:
    """``model`` with each account's option legs told which other legs its
    orders name with them (``pairs``, which ``grouping`` pairs by).
    ``pairs_of(alias)`` is that account's :func:`ordered_pairs`. Returns a new
    model, or the same object when nothing would change."""
    accounts, changed = [], False
    for acct in (model or {}).get("accounts") or ():
        found = {}
        for rank, pair in enumerate(pairs_of(acct.get("label"))):
            a, b = pair["symbols"]
            for mine, other in ((a, b), (b, a)):
                found.setdefault(mine, []).append(
                    {"with": other, "contracts": pair["contracts"], "rank": rank})
        positions = []
        for pos in acct.get("positions") or ():
            want = found.get(pos.get("symbol"))
            if pos.get("pairs") != want:
                changed = True
                pos = {k: v for k, v in pos.items() if k != "pairs"}
                if want:
                    pos["pairs"] = want
            positions.append(pos)
        accounts.append({**acct, "positions": positions})
    return {**model, "accounts": accounts} if changed else model


def _positive(value):
    got = _num(value)
    return got if got is not None and got > 0 else None


def _epoch(text):
    """Schwab's ``2026-11-30T20:50:02+0000`` as epoch seconds, else None. A
    time with no offset is not guessed at."""
    try:
        when = _dt.datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return None
    return when.timestamp() if when.tzinfo is not None else None


def fills_since(trade, fills, positions_at) -> list:
    """The ``fills`` that closed ``trade``'s contracts and that positions read
    at ``positions_at`` (epoch seconds) need not show yet. An older fill is
    already in them, so it is about an earlier trade in the same contracts."""
    if positions_at is None:
        return []
    return [f for f in fills or () if f["at"] > positions_at - FILL_GRACE_SEC
            and set(trade["symbols"]) <= set(f["symbols"])]


def is_closed(trade, fills, positions_at) -> bool:
    """Whether those fills closed ALL of ``trade``."""
    mine = fills_since(trade, fills, positions_at)
    return bool(mine) and sum(
        f["contracts"] or trade["contracts"] for f in mine) >= trade["contracts"]


def computed_rules(kind, tos):
    """The computed stop for each side, ``{"credit": rule, "debit": rule}``, or
    None for ``"none"``. ``kind`` is ``"thinkorswim"`` (follow
    ``tos_order.toml stop_type``), ``"fixed"`` or ``"trailing"``; ``tos`` is
    ``tos_order_config.settings()``."""
    if kind == "none":
        return None
    if kind == "thinkorswim":
        kind = tos["stop_type"]
    if kind == "trailing":
        return {side: {"kind": "trailing", "unit": "percent", "source": "computed",
                       "offset": tos[side]["trail_pct"]} for side in ("credit", "debit")}
    return {side: {"kind": "fixed", "source": "computed", "pct": tos[side]["stop_pct"]}
            for side in ("credit", "debit")}


def order_rule(trade, stops):
    """``trade``'s stop from the working ``stops`` of its account, or None when
    no order's contracts are exactly the trade's. With several, the one the
    mark reaches first is taken; a stated price is preferred to a trail.

    A stop that closes fewer contracts than the trade holds carries
    ``covers`` and ``of``, so the words can say it covers part of the trade.
    Its level still marks the trade's stop."""
    mine = [s for s in stops or () if s["symbols"] == trade["symbols"]]
    priced = [s for s in mine if s["price"] is not None]
    if priced:
        first = (min if trade["side"] == "credit" else max)(
            priced, key=lambda s: s["price"])
        rule = {"kind": "order", "source": "schwab", "price": first["price"]}
        if first["trail"]:
            rule["trail"] = first["trail"]
        return {**rule, **_coverage(trade, first)}
    for s in mine:
        return {"kind": "trailing", "source": "schwab", **s["trail"], **_coverage(trade, s)}
    return None


def _coverage(trade, stop) -> dict:
    """``{"covers", "of"}`` when ``stop`` closes only part of ``trade``, else {}."""
    covers, held = stop.get("contracts"), trade.get("contracts")
    if covers is None or not held or covers >= held:
        return {}
    return {"covers": covers, "of": held}


def best_mark(side, entry, mark, previous):
    """The best price the trade has shown: the LOWEST for a credit trade, the
    HIGHEST for a debit one, never worse than the opening price."""
    seen = [entry] + [v for v in (previous, mark) if v is not None]
    return min(seen) if side == "credit" else max(seen)


def stop_level(side, entry, best, rule):
    """``(stop, reference)`` for one trade's ``rule``. A working order's stop
    is its own price, measured from the opening price, or for a trailing order
    from the mark that level trails. A computed fixed stop
    sits ``pct`` from the opening price. A trailing stop sits its offset (a
    percentage, or a price distance) from the best mark: ABOVE it for a credit
    trade, below for a debit one."""
    up = side == "credit"
    if rule["kind"] == "order":
        return rule["price"], _trailed_mark(up, entry, rule)
    if rule["kind"] == "fixed":
        pct = rule["pct"] / 100.0
        return entry * (1 + pct if up else 1 - pct), entry
    if rule["unit"] == "value":
        return (best + rule["offset"] if up else best - rule["offset"]), best
    pct = rule["offset"] / 100.0
    if best < 0:                # a backspread past even: the trail still sits
        return best + abs(best) * pct * (1 if up else -1), best     # behind it
    return best * (1 + pct if up else 1 - pct), best


def _trailed_mark(up, entry, rule):
    """The mark a trailing order's stated level was set from, worked back from
    its own offset; the opening price for an order that does not trail."""
    trail, price = rule.get("trail"), rule["price"]
    if not trail:
        return entry
    if trail["unit"] == "value":
        return price - trail["offset"] if up else price + trail["offset"]
    factor = 1 + trail["offset"] / 100.0 * (1 if up else -1)
    return price / factor if factor > 0 else entry


def status(side, mark, stop, ref, near_pct) -> str:
    """``"breached"``, ``"near"`` or ``"ok"`` for a mark that IS a reading."""
    left = (stop - mark) if side == "credit" else (mark - stop)
    if left <= 0:
        return "breached"
    return "near" if left <= abs(stop - ref) * near_pct / 100.0 else "ok"


# ── the decision ─────────────────────────────────────────────────────────────

def step(memory, trades, now_ts, today, settings, rule_of):
    """One check. ``(alerts, memory)``: the notices to send now and the memory
    to carry (a new dict; ``memory`` is not changed). ``rule_of(trade)`` is the
    trade's stop rule, or None when it has no stop to judge: its best mark is
    still followed, its timers reset, and nothing is sent.

    Per trade the memory holds ``best`` (its best mark), ``seen`` (the last day
    it was open), ``sent`` (``{"near" | "breached": day}``) and the two timers
    ``near_since`` / ``breach_since`` (epoch seconds the condition has held
    from, or None).
    """
    alerts, out = [], {}
    confirm = settings["confirm_sec"]
    for trade in trades:
        mem = dict(memory.get(trade["key"]) or {})
        sent = {k: d for k, d in (mem.get("sent") or {}).items() if d == today}
        best = best_mark(trade["side"], trade["entry"], trade["mark"], _num(mem.get("best")))
        rule = rule_of(trade)
        stop, ref = (stop_level(trade["side"], trade["entry"], best, rule)
                     if rule is not None else (None, None))
        near_since, breach_since = mem.get("near_since"), mem.get("breach_since")

        if trade["mark"] is None or rule is None:
            state = None
            near_since = breach_since = None
        else:
            # ``best`` already counts this mark, which is safe: a mark that
            # sets a new best is by definition on the far side of the stop.
            state = status(trade["side"], trade["mark"], stop, ref, settings["near_pct"])
            breach_since = (breach_since or now_ts) if state == "breached" else None
            near_since = (near_since or now_ts) if state in ("near", "breached") else None

        level = None
        if breach_since is not None and now_ts - breach_since >= confirm:
            level = "breached"
        elif near_since is not None and now_ts - near_since >= confirm \
                and state == "near":
            level = "near"
        if level == "breached" and "breached" not in sent:
            sent["breached"] = sent["near"] = today
            alerts.append({**trade, "level": level, "stop": stop, "rule": rule})
        elif level == "near" and "near" not in sent:
            sent["near"] = today
            alerts.append({**trade, "level": level, "stop": stop, "rule": rule})

        out[trade["key"]] = {"best": best, "seen": today, "sent": sent,
                             "near_since": near_since, "breach_since": breach_since}

    # A trade that is not in this check keeps its memory for a few days: one
    # account's failed fetch must not send its notices a second time.
    for key, mem in memory.items():
        if key not in out and _days_between(mem.get("seen"), today) <= FORGET_DAYS:
            out[key] = {**mem, "near_since": None, "breach_since": None}
    return alerts, out


def stops_filled(memory, known, fills_of, today):
    """``(alerts, memory)``: one ``"filled"`` notice per stop order that filled
    on a trade in ``known`` (``{key: (trade, positions_at)}``, each trade as it
    was last listed), and the memory to carry (a new dict). ``fills_of`` gives
    an account's :func:`closing_fills`. Told once per fill, kept in ``sent``.
    """
    alerts, out = [], dict(memory)
    for key, (trade, positions_at) in known.items():
        for fill in fills_since(trade, fills_of(trade["account"]), positions_at):
            mem = out.get(key) or {"best": trade["entry"]}
            told = f"filled {fill['at']:.0f}"
            if not fill["stop"] or told in (mem.get("sent") or {}):
                continue
            out[key] = {**mem, "seen": today,
                        "sent": {**(mem.get("sent") or {}), told: today}}
            alerts.append({**trade, "level": "filled", "at": fill["at"],
                           "closed": fill["contracts"] or trade["contracts"]})
    return alerts, out


def _days_between(day, today) -> int:
    try:
        return (_dt.date.fromisoformat(today) - _dt.date.fromisoformat(day)).days
    except (TypeError, ValueError):
        return FORGET_DAYS + 1


# ── the words ────────────────────────────────────────────────────────────────

def message(alert) -> tuple:
    """``(title, lines)`` for one notice. No account number: the alias only."""
    credit = alert["side"] == "credit"
    name = f"{alert['underlying']} {alert['label']}"
    title = {"breached": f"Stop reached: {name}", "filled": f"Stop filled: {name}"
             }.get(alert["level"], f"Close to the stop: {name}")
    count = _count(alert["contracts"])
    opened = (f"opened for a {_px(alert['entry'])} credit" if credit
              else f"opened for a {_px(alert['entry'])} debit")
    if alert["level"] == "filled":
        at = _dt.datetime.fromtimestamp(alert["at"], _mc.CT).strftime("%H:%M:%S")
        part = (f" for {_count(alert['closed'])} of the {count} contracts"
                if alert["closed"] < alert["contracts"] else "")
        says = f"Your stop order at Schwab filled at {at} Central{part}. The trade {opened}."
    else:
        says = (f"{now_words(alert['side'], alert['mark'])}. Stop {_px(alert['stop'])} "
                f"({stop_words(alert['rule'])}), {opened}.")
    return title, [
        f"{alert['account']}: {alert['underlying']} {alert['expiry']} "
        f"{alert['strikes']} {alert['label']}, {count} "
        f"{'contract' if count == '1' else 'contracts'}",
        says,
        "A notice only: nothing was sent to Schwab.",
    ]


def _count(contracts) -> str:
    return f"{contracts:.0f}" if contracts == int(contracts) else f"{contracts:.2f}"


def stop_words(rule) -> str:
    """What kind of stop a notice is about, in the reader's words."""
    at_schwab = rule.get("source") == "schwab"
    part = (f", on {_count(rule['covers'])} of {_count(rule['of'])} contracts"
            if rule.get("covers") and rule.get("of") else "")
    if rule["kind"] == "order":
        return ("your trailing stop at Schwab" if rule.get("trail")
                else "your working stop at Schwab") + part
    if rule["kind"] == "trailing":
        return ("your trailing stop at Schwab, level estimated" + part if at_schwab
                else "computed trailing stop, estimated")
    return "computed fixed stop"


def send(alert, *, config=None) -> list:
    """Push one notice to the ``portfolio_stop`` category's channels; the
    channels a send was made on. Never raises."""
    title, lines = message(alert)
    return push(CATEGORY, title, lines,
                _DISCORD_AMBER if alert["level"] == "near" else _DISCORD_RED,
                config=config)


#: Telegram refuses a text over 4096 characters and Discord a description over
#: 4096. The text is escaped after it is split, so leave room.
MAX_CHARS = 3400


def split(title, lines) -> list:
    """``[(title, lines)]``: one message, or several numbered ones when the
    lines are too long for one. No line is lost."""
    parts, size = [[]], 0
    for line in lines:
        if parts[-1] and size + len(line) + 1 > MAX_CHARS:
            parts.append([])
            size = 0
        parts[-1].append(line)
        size += len(line) + 1
    if len(parts) == 1:
        return [(title, parts[0])]
    return [(f"{title} ({i} of {len(parts)})", part) for i, part in enumerate(parts, 1)]


def push(category, title, lines, color, *, config=None) -> list:
    """``title`` and ``lines`` to ``category``'s Telegram chat and Discord
    webhook; the channels a send was made on. Nothing is sent when
    notifications are off (the master switch, a dev checkout, a test run), the
    category is switched off, or no destination is set. Never raises."""
    from shared.notify.channels import (discord_target, load_config, send_discord,
                                        send_telegram, telegram_target)
    try:
        cfg = config if config is not None else load_config()
    except Exception:  # noqa: BLE001 - no config is "notifications off"
        return []
    if not isinstance(cfg, dict) or not cfg.get("enabled", True):
        return []
    sent = []
    try:
        tok, chat = telegram_target(cfg, category)
        if tok and chat not in (None, ""):
            send_telegram(tok, chat, "<b>" + html.escape(title) + "</b>\n" + "\n".join(
                html.escape(line) for line in lines))
            sent.append("telegram")
    except Exception as exc:  # noqa: BLE001 - the type only: the text holds the bot token
        log.warning("%s: telegram send failed (%s)", category, type(exc).__name__)
    try:
        webhook = discord_target(cfg, category)
        if webhook:
            send_discord(webhook, {"title": title, "description": "\n".join(lines),
                                   "color": color})
            sent.append("discord")
    except Exception as exc:  # noqa: BLE001
        log.warning("%s: discord send failed (%s)", category, type(exc).__name__)
    return sent


# ── the cycle ────────────────────────────────────────────────────────────────

def load_memory(path=None) -> dict:
    """The stored memory, timers dropped (a timer does not survive a restart).
    A missing or unreadable file is an empty memory."""
    try:
        raw = json.loads((path or memory_path()).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    return {k: {**v, "near_since": None, "breach_since": None}
            for k, v in raw.items() if isinstance(v, dict)}


def save_memory(memory, path=None) -> None:
    path = path or memory_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    kept = {k: {f: v for f, v in mem.items() if f in ("best", "seen", "sent")}
            for k, mem in memory.items()}
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(kept, indent=1, sort_keys=True), encoding="utf-8")
    tmp.replace(path)


def _utc(epoch) -> str:
    return _dt.datetime.fromtimestamp(epoch, _dt.timezone.utc) \
        .strftime("%Y-%m-%dT%H:%M:%S.000Z")


def fetch_orders(data, skip_words, now_ts, lookback_days) -> dict:
    """``{account alias: {"stops": working_stops, "fills": closing_fills,
    "pairs": ordered_pairs}}`` for every watched account. A READ through the proxy, one request per account.
    An account whose read fails is None (its stops are then unknown); raises
    only when the account list itself cannot be read."""
    out = {}
    accounts = [a for a in data.get_accounts() if a.get("hashValue")]
    for i, acct in enumerate(accounts):
        label = compute.account_label(acct.get("accountNumber"), i)
        if portfolio_config.goes_last(label, skip_words):
            continue
        try:
            orders = data.get_orders(
                acct["hashValue"], _utc(now_ts - lookback_days * 86400),
                _utc(now_ts + 86400), timeout=ORDERS_TIMEOUT_SEC)
            out[label] = {"stops": working_stops(orders), "fills": closing_fills(orders),
                          "pairs": ordered_pairs(orders),
                          "limits": working_limits(orders)}
        except Exception as exc:  # noqa: BLE001 - one account must not hide the rest
            out[label] = None
            # The account list is reused for an hour (audit API-07): a hash
            # Schwab no longer knows must be read again, not asked about.
            forget = getattr(data, "forget_accounts", None)
            if callable(forget):
                forget()
            # The type only: the request's text holds the account hash.
            log.warning("stop alerts: an account's orders could not be read (%s)",
                        type(exc).__name__)
    return out


class OrderBook:
    """Each watched account's working stops and closing fills, re-read every
    ``orders_sec`` in the session and every ``[refresh] offhours_sec`` outside
    it. A read that fails is tried again once, at the next check."""

    def __init__(self, fetch=fetch_orders, make_data=None, clock=time.monotonic):
        self._fetch = fetch
        self._make_data = make_data or compute.make_data
        self._clock = clock
        self._read = {}         # alias -> (monotonic time read, fetch_orders' entry)
        self._tried = None
        self._retry = False
        #: Set by the monitor: which interval, and so which age limit, applies.
        self.in_session = True

    def _every(self, settings):
        return (settings["orders_sec"] if self.in_session
                else portfolio_config.refresh()["offhours_sec"])

    def refresh(self, settings, now_ts, force=False) -> bool:
        """Read the orders again when the interval has passed, the last read
        failed, or ``force``; whether a read was made. Never raises; an account
        that could not be read keeps what it had, with its age."""
        mono = self._clock()
        due = self._tried is None or mono - self._tried >= self._every(settings)
        if not due and not force and not self._retry:
            return False
        self._tried = mono
        retrying, self._retry = self._retry and not due, False
        try:
            fresh = self._fetch(self._make_data(), settings["skip"], now_ts,
                                settings["orders_lookback_days"])
        except Exception as exc:  # noqa: BLE001
            log.warning("stop alerts: the account list could not be read (%s)",
                        type(exc).__name__)
            self._retry = not retrying
            return True
        for label, got in fresh.items():
            if got is not None:
                self._read[label] = (mono, got)
        self._retry = not retrying and any(got is None for got in fresh.values())
        return True

    def stops(self, label, settings):
        """``label``'s working stops, or None when they are unknown: never
        read, or last read too long ago."""
        got = self._read.get(label)
        if got is None:
            return None
        read_at, orders = got
        if self._clock() - read_at > self._every(settings) * ORDERS_STALE_FACTOR:
            return None
        return orders["stops"]

    def limits(self, label, settings):
        """``label``'s working take-profit orders (:func:`working_limits`), or
        None when its orders are unknown, as :meth:`stops`."""
        if self.stops(label, settings) is None:
            return None
        return self._read[label][1].get("limits") or []

    def fills(self, label) -> list:
        """``label``'s closing fills as last read. A fill does not go stale."""
        got = self._read.get(label)
        return got[1]["fills"] if got is not None else []

    def pairs(self, label) -> list:
        """``label``'s :func:`ordered_pairs` as last read."""
        got = self._read.get(label)
        return got[1]["pairs"] if got is not None else []


class Monitor:
    """The memory between checks, and the one function the scheduler calls."""

    def __init__(self, path=None, sender=send, orders=None):
        self._path = path
        self._sender = sender
        self._orders = orders or OrderBook()
        self._memory = None      # loaded on the first check
        self._stored = None      # what the file holds, to skip an unchanged write
        self._known = {}         # key -> (trade, positions_at), as last listed today
        self._ended = frozenset()    # keys still listed whose closing order filled
        self._was_open = False

    def cycle(self, state, now=None) -> list:
        """One check of ``state``'s accounts; the notices sent. Never raises."""
        try:
            return self._cycle(state, now)
        except Exception:  # noqa: BLE001 - the monitor must not stop the publish loop
            _degrade.degraded("portfolio.stop_alerts")
            return []

    def _cycle(self, state, now):
        settings = portfolio_config.stop_alerts()
        now = now or _dt.datetime.now(_mc.CT)
        in_session, reads_orders = _mc.is_session_open(now), settings["stop"] == "schwab"
        if not settings["enabled"] or not (in_session or reads_orders):
            return []
        with state.lock:
            model = state.raw_model
            live = state.proxy_up
            positions_at = state.positions_at
        # No per-account fetch, or the proxy down: nothing to judge. The
        # memory is left alone.
        if not live or "accounts" not in model:
            return []
        today, now_ts = now.date().isoformat(), now.timestamp()
        fresh = True
        if reads_orders:
            self._orders.in_session = in_session
            # One read as the session ends: a stop filled in its last minute.
            fresh = self._orders.refresh(settings, now_ts,
                                         force=self._was_open and not in_session)
            if fresh:
                with state.lock:
                    model = self.with_pairs(state.raw_model)
                    if model is not state.raw_model:
                        state.raw_model, state.dirty = model, True
        trades = watched_trades(model["accounts"], settings["skip"], today)
        self._was_open = in_session
        with _IO_LOCK:
            if self._memory is None:
                self._memory = load_memory(self._path)
            self._known = {
                **{k: v for k, v in self._known.items() if v[0]["day"] == today},
                **{t["key"]: ({**t, "day": today}, positions_at) for t in trades}}
            alerts, memory = self._judge(trades, positions_at, now_ts, today,
                                         settings, in_session)
            if alerts and not fresh:
                # About to say something about a stop read up to a minute ago:
                # the order may have filled or moved since.
                self._orders.refresh(settings, now_ts, force=True)
                alerts, memory = self._judge(trades, positions_at, now_ts, today,
                                             settings, in_session)
            self._memory = memory
            kept = {k: (m.get("best"), m.get("seen"), tuple(sorted((m.get("sent") or {}).items())))
                    for k, m in self._memory.items()}
            if (in_session or alerts) and kept != self._stored:
                # Written BEFORE the sends: a crash between the two loses one
                # notice rather than sending it on every restart.
                save_memory(self._memory, self._path)
                self._stored = kept
        for alert in alerts:
            self._sender(alert)
        return alerts

    def _judge(self, trades, positions_at, now_ts, today, settings, in_session):
        """``(alerts, memory)`` on the orders as last read. A trade whose
        closing order filled is not judged; outside the session none is."""
        alerts, memory = [], self._memory
        if settings["stop"] == "schwab":
            self._ended = frozenset(
                t["key"] for t in trades
                if is_closed(t, self._orders.fills(t["account"]), positions_at))
            alerts, memory = stops_filled(memory, self._known, self._orders.fills, today)
        else:
            self._ended = frozenset()
        if in_session:
            more, memory = step(memory, [t for t in trades if not self.ended(t)],
                                now_ts, today, settings, self._rules(settings))
            alerts = alerts + more
        return alerts, memory

    def with_pairs(self, model) -> dict:
        """``model`` with its option legs paired as the last read orders name
        them (:func:`with_pairs`). Never raises: without them the legs pair by
        the closest strikes."""
        try:
            return with_pairs(model, self._orders.pairs)
        except Exception:  # noqa: BLE001
            _degrade.degraded("portfolio.order_pairs")
            return model

    def ended(self, trade) -> bool:
        """Whether ``trade`` is already sold: still listed, but an order that
        closes it has filled since the positions were read."""
        return trade["key"] in self._ended

    def stops_known(self, trade, settings) -> bool:
        """Whether ``trade``'s stop can be told at all right now: False while
        its account's orders are unread or too old. Not "has a stop order"."""
        return (settings["stop"] != "schwab"
                or self._orders.stops(trade["account"], settings) is not None)

    def exits_of(self, trade, settings):
        """``{"stop": bool, "limit": bool}``: whether ``trade`` has a working
        stop order and a working take-profit at Schwab, each on exactly its
        contracts; None when that cannot be told (the orders are not read in
        ``stop = "schwab"`` mode only, or are unread or too old). Fetches
        nothing."""
        if settings["stop"] != "schwab":
            return None
        stops = self._orders.stops(trade["account"], settings)
        limits = self._orders.limits(trade["account"], settings)
        if stops is None or limits is None:
            return None
        return {"stop": order_rule(trade, stops) is not None,
                "limit": any(lim["symbols"] == trade["symbols"] for lim in limits)}

    def stop_of(self, trade, settings):
        """``(stop, rule)`` for ``trade`` as the notices would judge it, or
        None when the monitor has no stop for it. Reads what the last check
        left (the orders it read, the best mark it kept); fetches nothing."""
        tos = tos_order_config.settings()
        if settings["stop"] != "schwab":
            rule = computed_rules(settings["stop"], tos)[trade["side"]]
        else:
            stops = self._orders.stops(trade["account"], settings)
            rule = order_rule(trade, stops) if stops is not None else None
            if rule is None:
                fallback = computed_rules(settings["fallback"], tos)
                if stops is None or fallback is None:
                    return None
                rule = fallback[trade["side"]]
        best = best_mark(trade["side"], trade["entry"], trade["mark"],
                         _num(((self._memory or {}).get(trade["key"]) or {}).get("best")))
        return stop_level(trade["side"], trade["entry"], best, rule)[0], rule

    def _rules(self, settings):
        """``rule_of(trade)`` for this check."""
        tos = tos_order_config.settings()
        if settings["stop"] != "schwab":
            computed = computed_rules(settings["stop"], tos)
            return lambda trade: computed[trade["side"]]
        fallback = computed_rules(settings["fallback"], tos)

        def rule_of(trade):
            stops = self._orders.stops(trade["account"], settings)
            if stops is None:            # unknown is not "no stop"
                return None
            rule = order_rule(trade, stops)
            if rule is None and fallback is not None:
                rule = fallback[trade["side"]]
            return rule
        return rule_of


MONITOR = Monitor()
