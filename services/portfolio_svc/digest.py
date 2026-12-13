"""A scheduled summary of every open option trade and how it is doing.

Sent ``[digest] after_open_min`` minutes after the session's open and
``before_close_min`` minutes before its close (each a list; the close is the
day's own, so a half day's summary comes earlier). It is the Trade progress
table (``progress.read_trade``) in one push, worst first, with each trade's
open profit or loss. Rules only: it makes no Schwab call and no Claude call,
recommends nothing and sends nothing to Schwab.

* The accounts are the ones the stop notice watches (``[stop_alerts] skip``).
* A slot is sent ONCE. A service that was down at the time still sends it
  within ``grace_min``; later than that it is skipped, because an old summary
  reads as a current one.
* While the proxy is down or the accounts are not loaded, the slot waits (within
  its grace). No open trade sends nothing.
* What was sent is kept on disk, so a restart does not send it again. An account
  is its alias, never a number.
"""
import datetime as _dt
import json
import threading

from repo_paths import PORTFOLIO_ANALYZER
from services import _degrade
from services.portfolio_svc import progress, stop_alerts
from shared import market_calendar as _mc
from shared import portfolio_config, tos_order_config

from src import grouping  # noqa: E402  (stop_alerts puts portfolio-analyzer on sys.path)

CATEGORY = "portfolio_digest"
#: Verdicts in the order they are listed, the ones to look at first.
ORDER = ("Past its stop", "At risk", "Behind", "Target reached", "Near target",
         "Little change", "On track", "No price")
#: The verdicts the title counts.
LOOK = ("Past its stop", "At risk", "Target reached")

_IO_LOCK = threading.Lock()


def memory_path():
    """Which slots have been sent (gitignored)."""
    return PORTFOLIO_ANALYZER / "data" / "progress_digest.json"


# ── when ─────────────────────────────────────────────────────────────────────

def slots(day, settings) -> list:
    """``day``'s send times as ``[(id, instant)]``, earliest first; none outside
    the session. PURE but for the calendar."""
    if not _mc.is_trading_day(day):
        return []
    opened, closes = _mc.regular_open_on(day), _mc.session_close_on(day)
    at = {}
    for minutes in settings["after_open_min"]:
        at.setdefault(opened + _dt.timedelta(minutes=minutes), f"open+{minutes}")
    for minutes in settings["before_close_min"]:
        at.setdefault(closes - _dt.timedelta(minutes=minutes), f"close-{minutes}")
    return [(name, when) for when, name in sorted(at.items()) if opened <= when <= closes]


def due(now, sent, settings):
    """The ids of the slots to send now (one summary answers them all), given
    the ids already ``sent`` today."""
    if not _mc.is_session_open(now):
        return []
    grace = _dt.timedelta(minutes=settings["grace_min"])
    return [name for name, when in slots(now.date(), settings)
            if name not in sent and when <= now < when + grace]


# ── what ─────────────────────────────────────────────────────────────────────

def open_result(trade):
    """The trade's open profit (+) or loss (-) in dollars at its mark, before
    commissions, or None with no mark."""
    if trade["mark"] is None:
        return None
    per_share = (trade["entry"] - trade["mark"] if trade["side"] == "credit"
                 else trade["mark"] - trade["entry"])
    return per_share * trade["contracts"] * grouping.OPTION_MULTIPLIER


def _dollars(value) -> str:
    value = round(value, 2)
    return f"{'-' if value < 0 else '+'}${abs(value):,.2f}"


def _count(contracts) -> str:
    return f"{contracts:.0f}" if contracts == int(contracts) else f"{contracts:.2f}"


def _trades(n) -> str:
    return "1 open option trade" if n == 1 else f"{n} open option trades"


def _coming(reading) -> list:
    """What is coming up for the trade, without the "not known" lines (the
    Holdings page has those)."""
    return [e["text"] for e in reading.get("events") or ()
            if not e["kind"].endswith("_unknown")]


def build(readings) -> list:
    """``[(title, lines)]``: one message, or several when it is too long for
    one. ``readings`` are ``[{"trade", "verdict", "detail", "tone"}]``; an empty
    list builds nothing. A reading may carry ``events`` (``events.find``). PURE."""
    if not readings:
        return []
    look = sum(r["verdict"] in LOOK or any(e["warn"] for e in r.get("events") or ())
               for r in readings)
    title = _trades(len(readings))
    if look:
        title += f", {look} to look at"

    results = [open_result(r["trade"]) for r in readings]
    priced = [v for v in results if v is not None]
    lines = []
    if priced:
        missing = len(results) - len(priced)
        lines.append(f"Open profit and loss {_dollars(sum(priced))} before commissions"
                     + (f" ({missing} without a price left out)." if missing else "."))

    by_account = {}
    for r, value in zip(readings, results):
        by_account.setdefault(r["trade"]["account"], []).append((r, value))
    for account, rows in by_account.items():
        lines.append(f"{account}:")
        for r, value in sorted(rows, key=lambda x: (
                ORDER.index(x[0]["verdict"]), x[0]["trade"]["expiry"],
                str(x[0]["trade"]["underlying"]))):
            t = r["trade"]
            money = "" if value is None else f", {_dollars(value)}"
            lines.append(f"• {r['verdict']}{money}: {t['underlying']} {t['expiry']} "
                         f"{t['strikes']} {t['label']} ×{_count(t['contracts'])}. "
                         f"{' '.join([r['detail'], *_coming(r)])}")
    lines.append("A summary only: nothing was sent to Schwab.")
    return stop_alerts.split(title, lines)


def send(messages, readings, *, config=None) -> list:
    """Push the messages to the ``portfolio_digest`` channels, coloured by the
    worst trade; the channels of each send. Never raises."""
    verdicts = {r["verdict"] for r in readings}
    worst = next((v for v in ORDER if v in verdicts), "No price")
    color = progress._COLOR[progress.VERDICTS[worst]]
    return [stop_alerts.push(CATEGORY, title, lines, color, config=config)
            for title, lines in messages]


# ── the cycle ────────────────────────────────────────────────────────────────

class Digest:
    """What has been sent, and the function the scheduler calls."""

    def __init__(self, path=None, sender=send, monitor=None):
        self._path = path
        self._sender = sender
        self._monitor = monitor
        self._sent = None            # {slot id: day}, loaded on the first check

    def cycle(self, state, now=None) -> list:
        """Send the summary if one is due; the messages sent. Never raises."""
        try:
            return self._cycle(state, now)
        except Exception:  # noqa: BLE001 - must not stop the publish loop
            _degrade.degraded("portfolio.digest")
            return []

    def _cycle(self, state, now):
        settings = portfolio_config.digest()
        now = now or _dt.datetime.now(_mc.CT)
        if not settings["enabled"]:
            return []
        today = now.date().isoformat()
        with _IO_LOCK:
            if self._sent is None:
                self._sent = _load(self._path)
            names = due(now, {n for n, d in self._sent.items() if d == today}, settings)
        if not names:
            return []
        with state.lock:
            model = state.raw_model
            live = state.proxy_up
            prices = dict(state.prices)
        if not live or "accounts" not in model:
            return []                # the slot waits, within its grace
        readings = self._readings(model["accounts"], today, prices, now)
        messages = build(readings)
        with _IO_LOCK:
            # Before the sends: a crash between loses one summary, never repeats one.
            self._sent = {**{n: d for n, d in self._sent.items() if d == today},
                          **{n: today for n in names}}
            _save(self._sent, self._path)
        if messages:
            self._sender(messages, readings)
        return messages

    def _readings(self, accounts, today, prices, now) -> list:
        settings = portfolio_config.progress()
        stop_settings = portfolio_config.stop_alerts()
        monitor = self._monitor or stop_alerts.MONITOR
        tos = tos_order_config.settings()
        trades = [t for t in stop_alerts.watched_trades(
            accounts, stop_settings["skip"], today) if not monitor.ended(t)]
        coming = progress.coming_up(trades, prices, now)
        return [{"trade": trade, "events": coming.get(trade["key"], []),
                 **progress.read_trade(trade, today, settings, tos,
                                       lambda t: monitor.stop_of(t, stop_settings))}
                for trade in trades]


def _load(path=None) -> dict:
    try:
        raw = json.loads((path or memory_path()).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def _save(sent, path=None) -> None:
    path = path or memory_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(sent, indent=1, sort_keys=True), encoding="utf-8")
    tmp.replace(path)


DIGEST = Digest()
