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
  stop. A trailing order that states no price is followed from its own offset
  and the best mark seen, which is an estimate. A trade with no such order is
  judged against ``fallback``, a computed stop (the opening price moved by
  ``config/tos_order.toml``'s percentages, fixed or trailing), or not at all
  with ``fallback = "none"``. While
  the orders cannot be read, no trade is judged: unknown is not "no stop".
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
#: The orders read is trusted for this many times ``orders_sec``; past that the
#: stops are unknown and no trade is judged.
ORDERS_STALE_FACTOR = 5
ORDERS_TIMEOUT_SEC = 20

_IO_LOCK = threading.Lock()


def memory_path():
    """Where what was sent, and each trade's best mark, are kept (gitignored)."""
    return PORTFOLIO_ANALYZER / "data" / "stop_alerts.json"


# ── the trades ───────────────────────────────────────────────────────────────

def _px(value) -> str:
    return f"{value:.2f}"


def _trade(account, group):
    """One option group as a watched trade, or None when it cannot be watched
    (no expiration, no opening price). ``mark`` is None when it has no usable
    reading."""
    if not group.get("expiry") or not group.get("strikes"):
        return None
    legs = group.get("legs") or []
    contracts = abs(_num(group.get("contracts")) or 0.0)
    if not legs or not contracts:
        return None
    if group.get("kind") in grouping.COMBINED_KINDS:
        # A butterfly or an iron condor: one trade, priced as its net.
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
        if not mark > 0:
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
    ``[{"symbols", "price", "trail"}]``. PURE.

    ``symbols`` are the order's contracts, sorted. ``price`` is its
    ``stopPrice`` when it states one above zero. ``trail`` is ``{"unit":
    "percent" | "value", "offset"}`` for a trailing order. An order that is
    finished (:data:`DEAD_STATUSES`), is not a stop, or states neither a price
    nor a usable trail, is left out.
    """
    out = []

    def walk(order):
        if not isinstance(order, dict):
            return
        for child in order.get("childOrderStrategies") or ():
            walk(child)
        if str(order.get("status") or "").upper() in DEAD_STATUSES:
            return
        kind = str(order.get("orderType") or "").upper()
        price = _num(order.get("stopPrice"))
        price = price if price is not None and price > 0 else None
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
        out.append({"symbols": symbols, "price": price, "trail": trail})

    for order in orders if isinstance(orders, list) else ():
        walk(order)
    return out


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
    mark reaches first is taken; a stated price is preferred to a trail."""
    mine = [s for s in stops or () if s["symbols"] == trade["symbols"]]
    priced = [s["price"] for s in mine if s["price"] is not None]
    if priced:
        price = min(priced) if trade["side"] == "credit" else max(priced)
        return {"kind": "order", "source": "schwab", "price": price}
    for s in mine:
        return {"kind": "trailing", "source": "schwab", **s["trail"]}
    return None


def best_mark(side, entry, mark, previous):
    """The best price the trade has shown: the LOWEST for a credit trade, the
    HIGHEST for a debit one, never worse than the opening price."""
    seen = [entry] + [v for v in (previous, mark) if v is not None]
    return min(seen) if side == "credit" else max(seen)


def stop_level(side, entry, best, rule):
    """``(stop, reference)`` for one trade's ``rule``. A working order's stop
    is its own price, measured from the opening price. A computed fixed stop
    sits ``pct`` from the opening price. A trailing stop sits its offset (a
    percentage, or a price distance) from the best mark: ABOVE it for a credit
    trade, below for a debit one."""
    up = side == "credit"
    if rule["kind"] == "order":
        return rule["price"], entry
    if rule["kind"] == "fixed":
        pct = rule["pct"] / 100.0
        return entry * (1 + pct if up else 1 - pct), entry
    if rule["unit"] == "value":
        return (best + rule["offset"] if up else best - rule["offset"]), best
    pct = rule["offset"] / 100.0
    return best * (1 + pct if up else 1 - pct), best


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
    title = (f"Stop reached: {name}" if alert["level"] == "breached"
             else f"Close to the stop: {name}")
    count = alert["contracts"]
    count = f"{count:.0f}" if count == int(count) else f"{count:.2f}"
    now_words = "to buy back" if credit else "to sell"
    opened = (f"opened for a {_px(alert['entry'])} credit" if credit
              else f"opened for a {_px(alert['entry'])} debit")
    kind = stop_words(alert["rule"])
    return title, [
        f"{alert['account']}: {alert['underlying']} {alert['expiry']} "
        f"{alert['strikes']} {alert['label']}, {count} "
        f"{'contract' if count == '1' else 'contracts'}",
        f"Now {_px(alert['mark'])} {now_words}. Stop {_px(alert['stop'])} ({kind}), {opened}.",
        "A notice only: nothing was sent to Schwab.",
    ]


def stop_words(rule) -> str:
    """What kind of stop a notice is about, in the reader's words."""
    at_schwab = rule.get("source") == "schwab"
    if rule["kind"] == "order":
        return "your working stop at Schwab"
    if rule["kind"] == "trailing":
        return ("your trailing stop at Schwab, level estimated" if at_schwab
                else "computed trailing stop, estimated")
    return "computed fixed stop"


def send(alert, *, config=None) -> list:
    """Push one notice to the ``portfolio_stop`` category's channels; the
    channels a send was made on. Never raises."""
    title, lines = message(alert)
    return push(CATEGORY, title, lines,
                _DISCORD_RED if alert["level"] == "breached" else _DISCORD_AMBER,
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


def fetch_stops(data, skip_words, now_ts, lookback_days) -> dict:
    """``{account alias: [working stops]}`` for every watched account whose
    orders could be read. A READ through the proxy, one request per account.
    An account whose read fails is left out (its stops are then unknown);
    raises only when the account list itself cannot be read."""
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
            out[label] = working_stops(orders)
        except Exception as exc:  # noqa: BLE001 - one account must not hide the rest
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
    """Each watched account's working stops, re-read every ``orders_sec``."""

    def __init__(self, fetch=fetch_stops, make_data=None, clock=time.monotonic):
        self._fetch = fetch
        self._make_data = make_data or compute.make_data
        self._clock = clock
        self._stops = {}        # alias -> (monotonic time read, [stops])
        self._tried = None

    def refresh(self, settings, now_ts) -> None:
        """Read the orders again when ``orders_sec`` has passed. Never raises;
        an account that could not be read keeps what it had, with its age."""
        mono = self._clock()
        if self._tried is not None and mono - self._tried < settings["orders_sec"]:
            return
        self._tried = mono
        try:
            fresh = self._fetch(self._make_data(), settings["skip"], now_ts,
                                settings["orders_lookback_days"])
        except Exception as exc:  # noqa: BLE001
            log.warning("stop alerts: the account list could not be read (%s)",
                        type(exc).__name__)
            return
        for label, stops in fresh.items():
            self._stops[label] = (mono, stops)

    def stops(self, label, settings):
        """``label``'s working stops, or None when they are unknown: never
        read, or last read too long ago."""
        got = self._stops.get(label)
        if got is None:
            return None
        read_at, stops = got
        if self._clock() - read_at > settings["orders_sec"] * ORDERS_STALE_FACTOR:
            return None
        return stops


class Monitor:
    """The memory between checks, and the one function the scheduler calls."""

    def __init__(self, path=None, sender=send, orders=None):
        self._path = path
        self._sender = sender
        self._orders = orders or OrderBook()
        self._memory = None      # loaded on the first check
        self._stored = None      # what the file holds, to skip an unchanged write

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
        if not settings["enabled"] or not _mc.is_session_open(now):
            return []
        with state.lock:
            model = state.raw_model
            live = state.proxy_up
        # No per-account fetch, or the proxy down: nothing to judge. The
        # memory is left alone.
        if not live or "accounts" not in model:
            return []
        today = now.date().isoformat()
        trades = watched_trades(model["accounts"], settings["skip"], today)
        rule_of = self._rules(settings, now.timestamp())
        with _IO_LOCK:
            if self._memory is None:
                self._memory = load_memory(self._path)
            alerts, self._memory = step(self._memory, trades, now.timestamp(),
                                        today, settings, rule_of)
            kept = {k: (m.get("best"), m.get("seen"), tuple(sorted((m.get("sent") or {}).items())))
                    for k, m in self._memory.items()}
            if kept != self._stored:
                # Written BEFORE the sends: a crash between the two loses one
                # notice rather than sending it on every restart.
                save_memory(self._memory, self._path)
                self._stored = kept
        for alert in alerts:
            self._sender(alert)
        return alerts

    def stops_known(self, trade, settings) -> bool:
        """Whether ``trade``'s stop can be told at all right now: False while
        its account's orders are unread or too old. Not "has a stop order"."""
        return (settings["stop"] != "schwab"
                or self._orders.stops(trade["account"], settings) is not None)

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

    def _rules(self, settings, now_ts):
        """``rule_of(trade)`` for this check."""
        tos = tos_order_config.settings()
        if settings["stop"] != "schwab":
            computed = computed_rules(settings["stop"], tos)
            return lambda trade: computed[trade["side"]]
        self._orders.refresh(settings, now_ts)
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
