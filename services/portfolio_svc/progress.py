"""How each open option trade in a Schwab account is doing, in a word and a
sentence, for the Holdings tab's "Trade progress" table.

A trade is what ``stop_alerts`` watches: one Holdings option row, a vertical
spread as one trade. Its progress is where its mark stands between three
prices:

* the price it **opened** at;
* its **target**: the opening price moved by ``config/tos_order.toml``'s
  ``target_pct`` (the take-profit the ThinkorSwim orders use). Working target
  orders at Schwab are not read;
* its **stop**: the one ``stop_alerts`` judges it against (the working stop
  order at Schwab, else the computed stop), so this table and the stop notice
  cannot disagree. A trade the monitor has no stop for is measured against the
  computed one, and the sentence says which.

The verdict is one of a FIXED set (:data:`VERDICTS`), each with a fixed tone
the page maps to a fixed class. It describes; it recommends nothing and sends
nothing. The decision (:func:`read`) is pure and reads nothing but its
arguments; :func:`attach` is the one function that reads the service's state.
"""
import datetime as _dt

from services import _degrade
from services.portfolio_svc import stop_alerts
from shared import portfolio_config, tos_order_config

#: verdict -> tone. The tone is ``pos`` / ``neg`` / ``warn`` / ``flat``.
VERDICTS = {
    "Target reached": "pos",
    "Near target": "pos",
    "On track": "pos",
    "Little change": "flat",
    "Behind": "warn",
    "At risk": "neg",
    "Past its stop": "neg",
    "No price": "flat",
}


def _px(value) -> str:
    return f"{value:.2f}"


def target_level(side, entry, tos) -> float:
    """The take-profit price: BELOW the opening credit, ABOVE the opening debit."""
    pct = tos[side]["target_pct"] / 100.0
    return entry * (1 - pct) if side == "credit" else entry * (1 + pct)


def days_left(expiry, today):
    try:
        return (_dt.date.fromisoformat(expiry) - _dt.date.fromisoformat(today)).days
    except (TypeError, ValueError):
        return None


def _time_words(dte) -> str:
    if dte is None:
        return ""
    if dte <= 0:
        return "Expires today."
    return "1 day left." if dte == 1 else f"{dte} days left."


def read(trade, stop, stop_words, target, today, settings) -> dict:
    """``{"verdict", "tone", "detail"}`` for one trade. PURE.

    ``trade`` is a ``stop_alerts`` trade (``side``, ``entry``, ``mark``,
    ``expiry``); ``stop`` and ``target`` are prices, ``stop_words`` says where
    the stop comes from. ``settings`` is ``portfolio_config.progress()``.
    """
    side, entry, mark = trade["side"], trade["entry"], trade["mark"]
    dte = days_left(trade.get("expiry"), today)
    tail = f"Stop {_px(stop)} ({stop_words}). {_time_words(dte)}".strip()

    def out(verdict, sentence):
        return {"verdict": verdict, "tone": VERDICTS[verdict],
                "detail": f"{sentence} {tail}".strip()}

    if mark is None:
        return out("No price", "No usable price for this trade right now.")

    credit = side == "credit"
    now = f"Now {_px(mark)} {'to buy back' if credit else 'to sell'}"
    opened = f"opened at {_px(entry)}"
    gain = (entry - mark) if credit else (mark - entry)      # > 0 is profit
    past_stop = (mark >= stop) if credit else (mark <= stop)
    if past_stop:
        return out("Past its stop", f"{now}, {opened}: at or through the stop.")

    to_target = abs(target - entry)
    to_stop = (stop - entry) if credit else (entry - stop)    # <= 0: stop locks a profit
    flat = settings["flat_pct"] / 100.0
    late = dte is not None and dte <= settings["late_dte"]

    if gain >= 0:
        # Rounded: 0.2 of the way must not read as 0.19999999 at a threshold.
        share = round(gain / to_target, 6) if to_target > 0 else 0.0
        if share >= 1:
            return out("Target reached",
                       f"{now}, {opened}: the {_px(target)} target is reached.")
        if share >= settings["near_target_pct"] / 100.0:
            return out("Near target",
                       f"{now}, {opened}: {share:.0%} of the way to the {_px(target)} target.")
        if share < flat:
            return out("Little change", f"{now}, {opened}.")
        return out("On track",
                   f"{now}, {opened}: {share:.0%} of the way to the {_px(target)} target.")

    share = round((-gain) / to_stop, 6) if to_stop > 0 else 1.0
    toward = f"{now}, {opened}: {share:.0%} of the way to the stop"
    if share >= settings["at_risk_pct"] / 100.0:
        return out("At risk", f"{toward}.")
    if late:
        return out("At risk", f"{toward}, with little time left to recover.")
    if share < flat:
        return out("Little change", f"{now}, {opened}.")
    return out("Behind", f"{toward}.")


def rows_for(account_key, trades, today, settings, tos, stop_of) -> list:
    """The "Trade progress" rows for one account's trades. ``stop_of(trade)``
    is ``(stop, rule)`` from the stop monitor, or None when it has none."""
    rows = []
    for i, trade in enumerate(trades):
        got = stop_of(trade)
        if got is None:
            rule = stop_alerts.computed_rules("fixed", tos)[trade["side"]]
            got = (stop_alerts.stop_level(trade["side"], trade["entry"],
                                          trade["entry"], rule)[0], rule)
        stop, rule = got
        verdict = read(trade, stop, stop_alerts.stop_words(rule),
                       target_level(trade["side"], trade["entry"], tos), today, settings)
        rows.append({
            "row_id": f"{account_key}:progress:{i}",
            "trade": (f"{trade['underlying']} {trade['label']} "
                      f"{trade['strikes']} · {trade['expiry']}"),
            "verdict": verdict["verdict"],
            "verdict_tone": verdict["tone"],
            "detail": verdict["detail"],
        })
    return rows


def attach(payload, model, today=None, monitor=None) -> None:
    """Give each account section of ``payload`` its ``progress_rows``. Mutates
    ``payload["account_groups"]``. Never raises: a fault leaves the sections
    without the table and is counted as a degrade.

    The sections are in ``model["accounts"]`` order (``format_account_groups``),
    which is how a section finds its account's positions; a payload built with
    no per-account fetch (the "All accounts" section) gets no progress table.
    """
    try:
        settings = portfolio_config.progress()
        accounts = (model or {}).get("accounts")
        groups = payload.get("account_groups") or []
        if not settings["enabled"] or not accounts or len(accounts) != len(groups):
            return
        today = today or _dt.date.today().isoformat()
        monitor = monitor or stop_alerts.MONITOR
        tos = tos_order_config.settings()
        stop_settings = portfolio_config.stop_alerts()
        for n, (acct, group) in enumerate(zip(accounts, groups)):
            trades = stop_alerts.watched_trades([acct], [], today)
            group["progress_rows"] = rows_for(
                f"a{n}", trades, today, settings, tos,
                lambda trade: monitor.stop_of(trade, stop_settings))
    except Exception:  # noqa: BLE001 - the page keeps its other tables
        _degrade.degraded("portfolio.progress")
