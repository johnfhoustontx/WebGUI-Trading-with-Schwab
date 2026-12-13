"""What is coming up for each open option trade: an earnings report, an
ex-dividend date, and a short leg that could be assigned.

For each trade ``stop_alerts`` watches this says, as fixed kinds of line:

* **Earnings** inside the trade's life (``shared/earnings.py``'s calendar);
* **Ex-dividend** inside it, for a trade SHORT a call: the holder of a call in
  the money with less time value than the dividend gains by exercising the day
  before (``shared/dividends.py``);
* **Assignment**: a short leg in the money, and (a warning) one with little time
  left or little time value left;
* **Pin**: expiration day with the stock next to a short strike.

Rules it keeps:

* **Unknown is said, never read as clear.** A calendar that cannot speak for a
  symbol, or that has not been refreshed for ``calendar_max_age_days``, makes
  the date "not known". No stock price makes no assignment line either way.
* Index options settle in cash and cannot be assigned: they get none of this.
* **It only tells.** No order, no advice. The stock prices come off the quote
  stream the service already reads and the calendars from local stores: no
  Schwab request is made here.

The decision (:func:`find`) is pure. :class:`Calendars` reads the stores at most
every ``calendar_sec``; :class:`Notifier` pushes each WARNING line once (an
assignment or pin line once per session) after it has held ``notify_hold_sec``,
in the regular session, for the accounts the stop notice watches.
"""
import datetime as _dt
import json
import os
import sqlite3
import threading
import time

from repo_paths import PORTFOLIO_ANALYZER
from services import _degrade
from services.portfolio_svc import stop_alerts
from shared import dividends as _div
from shared import earnings as _earn
from shared import market_calendar as _mc
from shared import portfolio_config

CATEGORY = "portfolio_event"
_COLOR = 0xD68910
_IO_LOCK = threading.Lock()

#: Cash-settled, European: never assigned early. ``$`` is Schwab's own prefix;
#: the bare roots are what an option symbol carries.
_INDEX_ROOTS = frozenset({"SPX", "SPXW", "NDX", "NDXP", "RUT", "RUTW", "XSP",
                          "VIX", "VIXW", "DJX", "XEO"})
#: The kinds whose line is about today, so it may be told again next session.
_DAILY = ("assignment", "pin")


def memory_path():
    """Which lines have been pushed (gitignored)."""
    return PORTFOLIO_ANALYZER / "data" / "portfolio_events.json"


def is_index(symbol) -> bool:
    return isinstance(symbol, str) and (symbol.startswith("$") or symbol in _INDEX_ROOTS)


# ── the decision ─────────────────────────────────────────────────────────────

def _px(value) -> str:
    return f"{value:.2f}"


def _when(day, today) -> str:
    n = (_dt.date.fromisoformat(day) - _dt.date.fromisoformat(today)).days
    return "today" if n == 0 else "tomorrow" if n == 1 else f"in {n} days"


def _days(day, today) -> int:
    return (_dt.date.fromisoformat(day) - _dt.date.fromisoformat(today)).days


def moneyness(leg, price):
    """How far ``leg`` is in the money at the stock's ``price`` (negative: out),
    or None with no price."""
    if price is None:
        return None
    return price - leg["strike"] if leg["right"] == "C" else leg["strike"] - price


def time_value(leg, price):
    """The leg's mark above its intrinsic value, never below zero; None when it
    cannot be told."""
    inside = moneyness(leg, price)
    if inside is None or leg["mark"] is None:
        return None
    return max(0.0, leg["mark"] - max(0.0, inside))


def find(trade, price, earnings, dividends, today, settings) -> list:
    """The lines for one trade, ``[{"kind", "warn", "id", "text"}]``. PURE.

    ``price`` is the stock's, or None. ``earnings`` is ``(status, date)`` with
    status ``"upcoming"`` / ``"unknown"``. ``dividends`` is ``(status, rows)``
    with status ``"ok"`` / ``"none"`` / ``"unknown"`` and rows ``[{"ex_date",
    "amount"}]``. ``settings`` is ``portfolio_config.events()``.
    """
    symbol, expiry = trade["underlying"], trade["expiry"]
    if is_index(symbol):
        return []
    out = []

    def add(kind, warn, key, text):
        out.append({"kind": kind, "warn": bool(warn), "id": f"{kind}:{key}", "text": text})

    status, report = earnings
    if symbol not in settings["no_earnings"]:
        if status == "upcoming" and today <= report <= expiry:
            add("earnings", _days(report, today) <= settings["earnings_days"], report,
                f"Earnings {report} ({_when(report, today)}), before it expires.")
        elif status == "unknown":
            add("earnings_unknown", False, "", "Earnings date not known.")

    shorts = [leg for leg in trade["legs"] if leg["short"]]
    short_calls = [leg for leg in shorts if leg["right"] == "C"]
    if short_calls:
        status, rows = dividends
        # Today's ex-date is past: the holder had to exercise yesterday.
        ahead = [r for r in rows or () if today < r["ex_date"] <= expiry]
        for r in ahead:
            amount, ex = r.get("amount"), r["ex_date"]
            near = _days(ex, today) <= settings["dividend_days"]
            in_money = [leg for leg in short_calls
                        if (moneyness(leg, price) or 0.0) > 0]
            threatened = [leg for leg in in_money if amount is None
                          or time_value(leg, price) is None
                          or time_value(leg, price) < amount]
            paid = f"{_px(amount)} dividend" if amount is not None \
                else "dividend (amount not known)"
            text = f"Ex-dividend {ex} ({_when(ex, today)}), {paid}."
            if threatened:
                text += (f" The short {_px(threatened[0]['strike'])} call is in the money "
                         "and could be assigned before it.")
            add("dividend", near and threatened, ex, text)
        if status == "unknown":
            add("dividend_unknown", False, "", "Dividend date not known.")

    left = _days(expiry, today)
    for leg in shorts:
        inside = moneyness(leg, price)
        if inside is None:
            continue
        word = "call" if leg["right"] == "C" else "put"
        key = f"{leg['right']}{leg['strike']:.3f}"
        if inside > 0:
            tv = time_value(leg, price)
            text = f"The short {_px(leg['strike'])} {word} is {_px(inside)} in the money"
            thin = tv is not None and tv <= settings["assign_time_value"]
            late = left <= settings["assign_dte"]
            if tv is not None and (thin or late):
                text += f" with {_px(tv)} of time value left"
            if thin or late:
                text += ": it could be assigned"
            add("assignment", thin or late, key, text + ".")
        elif left == 0 and leg["strike"] > 0 \
                and -inside / leg["strike"] * 100.0 <= settings["pin_pct"]:
            add("pin", True, key, f"Expires today with the stock at {_px(price)}, next to "
                f"the short {_px(leg['strike'])} {word}: it could finish on either side.")
    return sorted(out, key=lambda e: not e["warn"])


# ── the calendars ────────────────────────────────────────────────────────────

def _readonly(path):
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True)


def _aged(day, today, limit) -> bool:
    try:
        return _days(str(day)[:10], today) < 0 - limit
    except ValueError:
        return True


def read_calendars(symbols, today, horizon, settings, *, earnings_db=None,
                   dividends_db=None):
    """``{symbol: {"earnings": (status, date), "dividends": (status, rows)}}``
    from the local stores. A store that is missing, unreadable or not refreshed
    within ``calendar_max_age_days`` says ``"unknown"`` for every symbol."""
    blank = {s: {"earnings": ("unknown", None), "dividends": ("unknown", [])}
             for s in symbols}
    under_test = bool(os.environ.get("PYTEST_CURRENT_TEST"))
    limit = settings["calendar_max_age_days"]
    path = earnings_db or _earn.DEFAULT_DB_PATH
    if not (under_test and earnings_db is None) and path.exists():
        conn = None
        try:
            conn = _readonly(path)
            if not _aged(_earn.last_recorded(conn), today, limit):
                as_of = _dt.date.fromisoformat(today)
                since = (as_of - _dt.timedelta(days=limit)).isoformat()
                for s in symbols:
                    row = _earn.lookup(conn, s, as_of=as_of, recorded_since=since)
                    # Nothing listed is "not known": the vendor lists a report
                    # only once it has a date for it.
                    if row is not None:
                        blank[s]["earnings"] = ("upcoming", row["report_date"])
        except Exception:  # noqa: BLE001 - unknown, and counted
            _degrade.degraded("portfolio.events_earnings")
        finally:
            if conn is not None:
                conn.close()
    path = dividends_db or _div.DEFAULT_DB_PATH
    if not (under_test and dividends_db is None) and path.exists():
        conn = None
        try:
            conn = _readonly(path)
            if not _aged(_div.last_run_day(conn), today, limit):
                statuses = _div.coverage(conn, symbols)
                rows = {}
                for r in _div.upcoming(conn, symbols, today, horizon):
                    rows.setdefault(r["symbol"], []).append(r)
                for s in symbols:
                    status = statuses.get(s, "unknown")
                    if status in ("ok", "none"):
                        blank[s]["dividends"] = (status, rows.get(s, []))
        except Exception:  # noqa: BLE001
            _degrade.degraded("portfolio.events_dividends")
        finally:
            if conn is not None:
                conn.close()
    return blank


class Calendars:
    """The calendars' answers, re-read every ``calendar_sec`` (or when the day
    or the symbols change)."""

    def __init__(self, read=read_calendars, clock=time.monotonic):
        self._read = read
        self._clock = clock
        self._lock = threading.Lock()
        self._key = self._at = None
        self._answers = {}

    def get(self, trades, today, settings) -> dict:
        symbols = tuple(sorted({t["underlying"] for t in trades
                                if t["underlying"] and not is_index(t["underlying"])}))
        if not symbols:
            return {}
        horizon = max(t["expiry"] for t in trades)
        key = (symbols, today, horizon)
        with self._lock:
            mono = self._clock()
            if key != self._key or mono - self._at >= settings["calendar_sec"]:
                self._answers = self._read(symbols, today, horizon, settings)
                self._key, self._at = key, mono
            return self._answers


CALENDARS = Calendars()


# ── prices ───────────────────────────────────────────────────────────────────

def price_of(prices, symbol, now, settings, clock=time.monotonic):
    """``symbol``'s last streamed price, or None: never streamed, or (in the
    session) older than ``price_max_age_sec``. Off the session the last price
    is the price."""
    got = (prices or {}).get(symbol)
    if got is None:
        return None
    price, at = got
    if _mc.is_session_open(now) and clock() - at > settings["price_max_age_sec"]:
        return None
    return price


def lines_for(trades, prices, now, settings, calendars=None) -> dict:
    """``{trade key: [lines]}`` for ``trades``."""
    if not settings["enabled"]:
        return {}
    today = now.date().isoformat()
    answers = (calendars or CALENDARS).get(trades, today, settings)
    out = {}
    for t in trades:
        a = answers.get(t["underlying"]) or {}
        out[t["key"]] = find(t, price_of(prices, t["underlying"], now, settings),
                             a.get("earnings", ("unknown", None)),
                             a.get("dividends", ("unknown", [])), today, settings)
    return out


# ── the push ─────────────────────────────────────────────────────────────────

def step(memory, lines, now_ts, today, settings):
    """One check. ``(alerts, memory)``. PURE.

    ``lines`` is ``[(trade, line)]``, the warning lines true now. Per line the
    memory holds ``since`` (the epoch second it has held from), ``sent`` (the
    day it was pushed) and ``seen``."""
    alerts, out = [], {}
    for trade, line in lines:
        key = f"{trade['key']}|{line['id']}"
        mem = dict(memory.get(key) or {})
        since = mem.get("since")
        since = now_ts if since is None else since
        sent = mem.get("sent")
        done = sent == today if line["kind"] in _DAILY else sent is not None
        if not done and now_ts - since >= settings["notify_hold_sec"]:
            sent = today
            alerts.append((trade, line))
        out[key] = {"since": since, "sent": sent, "seen": today}
    for key, mem in memory.items():
        if key not in out and stop_alerts._days_between(
                mem.get("seen"), today) <= settings["earnings_days"] + stop_alerts.FORGET_DAYS:
            out[key] = {**mem, "since": None}
    return alerts, out


def message(alerts) -> list:
    """``[(title, lines)]`` for the lines to push now. The alias, never a number."""
    names = []
    for trade, _line in alerts:
        name = f"{trade['underlying']} {trade['label']}"
        if name not in names:
            names.append(name)
    title = "Coming up: " + (names[0] if len(names) == 1 else f"{len(names)} option trades")
    lines = [f"{t['account']}: {t['underlying']} {t['expiry']} {t['strikes']} {t['label']}. "
             f"{line['text']}" for t, line in alerts]
    return stop_alerts.split(title, lines + ["A notice only: nothing was sent to Schwab."])


def send(alerts, *, config=None) -> list:
    return [stop_alerts.push(CATEGORY, title, lines, _COLOR, config=config)
            for title, lines in message(alerts)]


class Notifier:
    """The memory between checks, and the function the scheduler calls."""

    def __init__(self, path=None, sender=send, calendars=None):
        self._path = path
        self._sender = sender
        self._calendars = calendars
        self._memory = None
        self._written = None

    def cycle(self, state, now=None) -> list:
        """One check of ``state``'s watched accounts; the lines pushed. Never
        raises."""
        try:
            return self._cycle(state, now)
        except Exception:  # noqa: BLE001 - must not stop the publish loop
            _degrade.degraded("portfolio.events")
            return []

    def _cycle(self, state, now):
        settings = portfolio_config.events()
        now = now or _dt.datetime.now(_mc.CT)
        if not settings["enabled"] or not settings["notify"] \
                or not _mc.is_session_open(now):
            return []
        with state.lock:
            model = state.raw_model
            live = state.proxy_up
            prices = dict(state.prices)
        if not live or "accounts" not in model:
            return []
        today = now.date().isoformat()
        trades = [t for t in stop_alerts.watched_trades(
            model["accounts"], portfolio_config.stop_alerts()["skip"], today)
            if not stop_alerts.MONITOR.ended(t)]
        found = lines_for(trades, prices, now, settings, self._calendars)
        warnings = [(t, line) for t in trades for line in found.get(t["key"], ())
                    if line["warn"]]
        with _IO_LOCK:
            if self._memory is None:
                self._memory = _load(self._path)
            alerts, self._memory = step(self._memory, warnings, now.timestamp(),
                                        today, settings)
            stored = {k: {"sent": m.get("sent"), "seen": m.get("seen")}
                      for k, m in self._memory.items()}
            if stored != self._written:
                # Before the send: a crash between loses a notice, never repeats one.
                _save(stored, self._path)
                self._written = stored
        if alerts:
            self._sender(alerts)
        return alerts


def _load(path=None) -> dict:
    try:
        raw = json.loads((path or memory_path()).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in raw.items() if isinstance(v, dict)} \
        if isinstance(raw, dict) else {}


def _save(stored, path=None) -> None:
    path = path or memory_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(stored, indent=1, sort_keys=True), encoding="utf-8")
    tmp.replace(path)


NOTIFIER = Notifier()
