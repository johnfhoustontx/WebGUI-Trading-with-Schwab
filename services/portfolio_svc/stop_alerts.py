"""A notice when an open option trade in a Schwab account nears its stop.

The Portfolio service already holds every account's positions in memory and
re-values each option leg at Schwab's MARK as the option stream ticks
(``scheduler`` + ``src.live.apply_option_tick``). This module reads that model
every ``[stop_alerts] interval_sec`` in the regular session and sends ONE push
when a trade's mark is close to its stop and ONE when it is through it.

Rules it keeps:

* **It only tells.** Nothing here places, replaces or cancels an order, and
  nothing here calls Schwab or the proxy: the marks are the ones the page shows.
* **A trade is what the Holdings tab shows as one option row**
  (``src.grouping``): a vertical spread is ONE trade priced as a spread, an
  unpaired leg is a single option. An iron condor is its two spreads.
* **The stop is computed, not read from Schwab.** A Schwab position carries no
  stop, so it is the opening price moved by the percentages the ThinkorSwim
  orders use (``config/tos_order.toml``): fixed at ``stop_pct`` from the opening
  price, or trailing the best mark by ``trail_pct``. The trailing stop knows
  only the marks seen since the trade was first watched, so it estimates
  ThinkorSwim's own.
* **No reading is not a breach.** A leg with no market value, or a trade whose
  mark comes out at zero or below, has no mark: its timers reset and nothing
  is sent.
* **Once each, per trade, per session.** A notice goes out after the condition
  has held for ``confirm_sec``; what was sent is kept on disk, so a restart or
  a promote does not send it again. A trade that goes straight through its stop
  gets the "through" notice only.
* No account number is read here: an account is the alias ``compute`` gave it.

The decisions are pure and unit-tested; ``cycle`` is the one function with I/O.
"""
import datetime as _dt
import html
import json
import logging
import threading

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
    if group.get("kind") == "spread":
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

    strikes = "/".join(_px(k) for k in (
        (group["short_strike"], group["long_strike"])
        if group.get("kind") == "spread" else group["strikes"]))
    key = "|".join((str(account), str(group.get("underlying")), group["expiry"],
                    str(group.get("right")), group.get("kind") or "", side, strikes))
    return {"key": key, "account": account, "underlying": group.get("underlying"),
            "expiry": group["expiry"], "label": group.get("label") or "Option",
            "strikes": strikes, "contracts": contracts, "side": side,
            "entry": entry, "mark": mark}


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

def stop_rule(settings, tos) -> dict:
    """``{"kind", "credit", "debit"}``: fixed or trailing, and the percentage
    each side's stop sits from its reference price. ``settings`` is
    ``portfolio_config.stop_alerts()``, ``tos`` is ``tos_order_config.settings()``."""
    kind = settings["stop"]
    if kind == "thinkorswim":
        kind = tos["stop_type"]
    field = "trail_pct" if kind == "trailing" else "stop_pct"
    return {"kind": kind, "credit": tos["credit"][field], "debit": tos["debit"][field]}


def best_mark(side, entry, mark, previous):
    """The best price the trade has shown: the LOWEST for a credit trade, the
    HIGHEST for a debit one, never worse than the opening price."""
    seen = [entry] + [v for v in (previous, mark) if v is not None]
    return min(seen) if side == "credit" else max(seen)


def stop_level(side, entry, best, rule):
    """``(stop, reference)``. A credit trade's stop is ABOVE its reference (the
    opening credit, or the lowest mark when trailing); a debit trade's is
    below."""
    ref = best if rule["kind"] == "trailing" else entry
    pct = rule[side] / 100.0
    return (ref * (1 + pct), ref) if side == "credit" else (ref * (1 - pct), ref)


def status(side, mark, stop, ref, near_pct) -> str:
    """``"breached"``, ``"near"`` or ``"ok"`` for a mark that IS a reading."""
    left = (stop - mark) if side == "credit" else (mark - stop)
    if left <= 0:
        return "breached"
    return "near" if left <= abs(stop - ref) * near_pct / 100.0 else "ok"


# ── the decision ─────────────────────────────────────────────────────────────

def step(memory, trades, now_ts, today, settings, rule):
    """One check. ``(alerts, memory)``: the notices to send now and the memory
    to carry (a new dict; ``memory`` is not changed).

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
        stop, ref = stop_level(trade["side"], trade["entry"], best, rule)
        near_since, breach_since = mem.get("near_since"), mem.get("breach_since")

        if trade["mark"] is None:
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
            alerts.append({**trade, "level": level, "stop": stop, "rule": rule["kind"]})
        elif level == "near" and "near" not in sent:
            sent["near"] = today
            alerts.append({**trade, "level": level, "stop": stop, "rule": rule["kind"]})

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
    kind = "trailing stop, estimated" if alert["rule"] == "trailing" else "fixed stop"
    return title, [
        f"{alert['account']}: {alert['underlying']} {alert['expiry']} "
        f"{alert['strikes']} {alert['label']}, {count} "
        f"{'contract' if count == '1' else 'contracts'}",
        f"Now {_px(alert['mark'])} {now_words}. Stop {_px(alert['stop'])} ({kind}), {opened}.",
        "A notice only: nothing was sent to Schwab.",
    ]


def send(alert, *, config=None) -> list:
    """Push one notice to the ``portfolio_stop`` category's channels; the
    channels a send was made on. Never raises."""
    from shared.notify.channels import (discord_target, load_config, send_discord,
                                        send_telegram, telegram_target)
    try:
        cfg = config if config is not None else load_config()
    except Exception:  # noqa: BLE001 - no config is "notifications off"
        return []
    if not isinstance(cfg, dict) or not cfg.get("enabled", True):
        return []
    title, lines = message(alert)
    sent = []
    try:
        tok, chat = telegram_target(cfg, CATEGORY)
        if tok and chat not in (None, ""):
            send_telegram(tok, chat, "<b>" + html.escape(title) + "</b>\n" + "\n".join(
                html.escape(line) for line in lines))
            sent.append("telegram")
    except Exception as exc:  # noqa: BLE001 - the type only: the text holds the bot token
        log.warning("stop alert: telegram send failed (%s)", type(exc).__name__)
    try:
        webhook = discord_target(cfg, CATEGORY)
        if webhook:
            send_discord(webhook, {
                "title": title, "description": "\n".join(lines),
                "color": _DISCORD_RED if alert["level"] == "breached" else _DISCORD_AMBER})
            sent.append("discord")
    except Exception as exc:  # noqa: BLE001
        log.warning("stop alert: discord send failed (%s)", type(exc).__name__)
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


class Monitor:
    """The memory between checks, and the one function the scheduler calls."""

    def __init__(self, path=None, sender=send):
        self._path = path
        self._sender = sender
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
        rule = stop_rule(settings, tos_order_config.settings())
        with _IO_LOCK:
            if self._memory is None:
                self._memory = load_memory(self._path)
            alerts, self._memory = step(self._memory, trades, now.timestamp(),
                                        today, settings, rule)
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


MONITOR = Monitor()
