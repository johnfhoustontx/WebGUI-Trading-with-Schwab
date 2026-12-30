"""How each open option trade in a Schwab account is doing, in a word and a
sentence, for the Progress column of the Holdings tab's Options table (the
word in the cell, the sentence on hover). There was a "Trade progress" table
of its own until 2026-11-29; ``progress_rows`` is still published, for the
dividend pull and the summary.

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

**A push when a verdict changes** (:class:`Notifier`, ``[progress] notify``).
In the regular session, a trade in a watched account whose verdict has moved
to one of ``notify_verdicts`` and stayed there ``notify_hold_sec`` gets ONE
push naming the old and the new verdict. Once per verdict per trade per
session, so a mark sitting on a line cannot send twice; the first sight of a
trade sets its baseline and sends nothing, unless it is already *At risk* and
stays so (a trade can be in trouble before the service first reads it); "No price" is no verdict and
changes nothing, and neither does a trade whose account's orders are unread
(its stop is then unknown). What was last confirmed and sent is kept on disk, so a
restart sends nothing again. *Past its stop* is left out as shipped: the stop
notice already says it.
"""
import datetime as _dt
import json
import threading

from repo_paths import PORTFOLIO_ANALYZER
from services import _degrade
from services.portfolio_svc import chances, events, rescue_spec, stop_alerts
from shared import market_calendar as _mc
from shared import portfolio_config, tos_order_config

CATEGORY = "portfolio_progress"
_COLOR = {"pos": 0x27AE60, "neg": 0xC0392B, "warn": 0xD68910, "flat": 0x7F8C8D}
_IO_LOCK = threading.Lock()


def memory_path():
    """Where each trade's confirmed verdict and sent notices are kept."""
    return PORTFOLIO_ANALYZER / "data" / "progress_alerts.json"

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


#: Verdicts worth a push even on a trade's first sight, when there is no
#: earlier one to have changed from.
FIRST_SIGHT = frozenset({"At risk", "Past its stop"})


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
    now = stop_alerts.now_words(side, mark)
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


def read_trade(trade, today, settings, tos, stop_of) -> dict:
    """:func:`read` for ``trade`` against its :func:`levels`."""
    stop, rule, target = levels(trade, tos, stop_of)
    return read(trade, stop, stop_alerts.stop_words(rule), target, today, settings)


def levels(trade, tos, stop_of):
    """``(stop, stop rule, target)``: the two prices ``trade`` is measured
    against. The stop is the one ``stop_of(trade)`` gives (``(stop, rule)`` from
    the stop monitor), or the computed fixed stop when it gives None."""
    got = stop_of(trade)
    if got is None:
        rule = stop_alerts.computed_rules("fixed", tos)[trade["side"]]
        got = (stop_alerts.stop_level(trade["side"], trade["entry"],
                                      trade["entry"], rule)[0], rule)
    return (*got, target_level(trade["side"], trade["entry"], tos))


def coming_up(trades, prices, now) -> dict:
    """``{trade key: [lines]}`` (``events.lines_for``); empty on any fault,
    which is counted: the progress itself stands without it."""
    try:
        return events.lines_for(trades, prices, now, portfolio_config.events())
    except Exception:  # noqa: BLE001
        _degrade.degraded("portfolio.coming_up")
        return {}


def rows_for(account_key, trades, today, settings, tos, stop_of, coming=None) -> list:
    """The "Trade progress" rows for one account's trades. ``stop_of(trade)``
    is ``(stop, rule)`` from the stop monitor, or None when it has none;
    ``coming`` is :func:`coming_up`'s answer. ``underlying`` is what the trade
    service's dividend pull reads (``services/trade_svc/dividends.py``)."""
    rows = []
    for i, trade in enumerate(trades):
        verdict = read_trade(trade, today, settings, tos, stop_of)
        lines = (coming or {}).get(trade["key"]) or []
        rows.append({
            "underlying": trade["underlying"],
            "coming": " ".join(line["text"] for line in lines) or "–",
            "coming_tone": "warn" if any(line["warn"] for line in lines) else "flat",
            # Only the warning lines: the hover text of the page's amber mark.
            "coming_warn": "\n".join(line["text"] for line in lines if line["warn"]),
            "row_id": f"{account_key}:progress:{i}",
            "trade": (f"{trade['underlying']} {trade['label']} "
                      f"{trade['strikes']} · {trade['expiry']}"),
            "verdict": verdict["verdict"],
            "verdict_tone": verdict["tone"],
            "detail": verdict["detail"],
        })
    return rows


def option_cells(row) -> dict:
    """What one progress row puts on its trade's Options row: the Progress
    column's verdict and tone, and the hover text (where it stands, then what
    is coming up when there is anything), and the warnings alone for the amber
    mark's own hover text."""
    coming = row["coming"] if row["coming"] != "–" else ""
    return {"verdict": row["verdict"], "verdict_tone": row["verdict_tone"],
            "verdict_detail": "\n".join(p for p in (row["detail"], coming) if p),
            "coming_tone": row["coming_tone"],
            "coming_warn": row.get("coming_warn", "")}


def rescue_cells(group, verdict, settings) -> dict:
    """What gives an Options row its Rescue button: the trade as the rescue
    engine reads it (``rescue_spec``) and the dialog's name for it, when
    ``[rescue]`` is on, ``verdict`` is one of its words and the engine can
    read the trade. Empty otherwise, and the row then has no button."""
    if not settings["enabled"] or verdict not in settings["verdicts"]:
        return {}
    spec = rescue_spec.spec_for(group)
    if spec is None:
        return {}
    return {"rescue_spec": spec, "rescue_title": rescue_spec.title_for(group)}


def chance_cells(group, trade, tos, stop_of, prices, indexes, now) -> dict:
    """The thermometer's three chances for an Options row (``chances``), empty
    when they cannot be told. Never raises: a fault leaves the plain button and
    is counted."""
    try:
        got = exit_legs(group)
        if got is None:
            return {}
        stop, _rule, target = levels(trade, tos, stop_of)
        spot = chances.price_of(
            trade["underlying"],
            events.price_of(prices, trade["underlying"], now, portfolio_config.events()),
            indexes)
        return chances.cells(chances.READER.get(
            trade, [leg["qty"] for leg in got[0]], spot, stop, target, now,
            portfolio_config.chances()))
    except Exception:  # noqa: BLE001
        _degrade.degraded("portfolio.chances")
        return {}


def review_cells(group, row, settings) -> dict:
    """What gives an Options row its Review button (``[review]``): the trade as
    the rescue engine reads it, with the dialog's name for it and the trade's
    own Progress word and sentence, which the review reads as facts. On every
    verdict. Empty when ``[review]`` is off or the engine cannot read the
    trade, and the row then has no button."""
    if not settings.get("enabled"):
        return {}
    spec = rescue_spec.spec_for(group)
    if spec is None:
        return {}
    return {"review_spec": {**spec, "title": rescue_spec.title_for(group),
                            "verdict": row.get("verdict"),
                            "verdict_detail": row.get("verdict_detail")}}


#: The ``missing`` words of an exits spec, in the order the dialog lists them.
EXIT_KINDS = ("limit", "stop")


def exit_legs(group):
    """``(legs, contracts)``: the group's option legs in the live-order shape
    (``{"kind", "side", "strike", "qty", "expiration"}``, ``qty`` per unit, so a
    butterfly's body is 2), and how many units it holds; None when a leg
    cannot be read or does not divide by the units. PURE."""
    contracts = abs(stop_alerts._num(group.get("contracts")) or 0.0)
    legs = group.get("legs") or []
    if not legs or not contracts or contracts != int(contracts):
        return None
    out = []
    for leg in legs:
        occ = stop_alerts.grouping.parse_option_symbol(leg.get("symbol"))
        qty = stop_alerts._num(leg.get("quantity"))
        if not occ or not qty:
            return None
        per = abs(qty) / contracts
        if per != int(per):
            return None
        out.append({"kind": "call" if occ["right"] == "C" else "put",
                    "side": "long" if qty > 0 else "short",
                    "strike": occ["strike"], "qty": int(per),
                    "expiration": occ["expiry"]})
    return out, int(contracts)


def exits_cells(group, trade, have) -> dict:
    """What gives an Options row its Exits button (2026-12-19): the trade's
    legs, its units, the price it opened at and which exits it LACKS at
    Schwab, for the page to write the ThinkorSwim stop and take-profit. Empty,
    so no button, when it has both, when that cannot be told (``have`` None:
    the account's orders are not read), or when the legs cannot be read."""
    if have is None or (have.get("stop") and have.get("limit")):
        return {}
    got = exit_legs(group)
    if got is None:
        return {}
    legs, contracts = got
    return {"exits_spec": {
        "symbol": trade["underlying"], "legs": legs, "contracts": contracts,
        "price": round(trade["entry"], 4), "debit": trade["side"] == "debit",
        "missing": [k for k in EXIT_KINDS if not have.get(k)],
        "title": f"{trade['underlying']} {trade['label']} {trade['strikes']} · {trade['expiry']}"}}


def attach(payload, model, today=None, monitor=None, prices=None, now=None,
           bus=None) -> None:
    """Give each account section of ``payload`` its ``progress_rows``, and each
    of its ``option_rows`` its trade's progress (:func:`option_cells`): the
    page shows it as the Options table's last column. Mutates
    ``payload["account_groups"]``. Never raises: a fault leaves the sections
    without the progress and is counted as a degrade.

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
        now = now or _dt.datetime.now(_mc.CT)
        today = today or now.date().isoformat()
        monitor = monitor or stop_alerts.MONITOR
        tos = tos_order_config.settings()
        stop_settings = portfolio_config.stop_alerts()
        rescue = portfolio_config.rescue()
        review = portfolio_config.review()
        indexes = {}
        if bus is not None:
            try:
                indexes = chances.index_prices(bus, now, portfolio_config.events())
            except Exception:  # noqa: BLE001 - an index trade then has no chances
                _degrade.degraded("portfolio.index_prices")

        def stop_of(trade):
            return monitor.stop_of(trade, stop_settings)

        for n, (acct, group) in enumerate(zip(accounts, groups)):
            # The account's option groups in the order the Options table's
            # rows were built in (``view_model.format_account_groups``): the
            # i-th group is the row ``a<n>:opt:<i>``.
            option_groups = stop_alerts.grouping.group_positions(
                acct.get("positions")).get("options") or []
            watched = [
                (i, trade) for i, trade in enumerate(
                    stop_alerts._trade(acct.get("label"), g) for g in option_groups)
                if trade is not None and trade["expiry"] >= today
                and not monitor.ended(trade)]
            trades = [trade for _i, trade in watched]
            rows = rows_for(
                f"a{n}", trades, today, settings, tos, stop_of,
                coming_up(trades, prices, now))
            group["progress_rows"] = rows
            on_row = {r.get("row_id"): r for r in group.get("option_rows") or []}
            for (i, _trade), row in zip(watched, rows):
                target = on_row.get(f"a{n}:opt:{i}")
                if target is not None:
                    target.update(option_cells(row))
                    target.update(rescue_cells(option_groups[i], row["verdict"], rescue))
                    target.update(review_cells(option_groups[i], target, review))
                    if "rescue_spec" in target or "review_spec" in target:
                        target.update(chance_cells(option_groups[i], _trade, tos, stop_of,
                                                   prices, indexes, now))
                    target.update(exits_cells(option_groups[i], _trade,
                                              monitor.exits_of(_trade, stop_settings)))
    except Exception:  # noqa: BLE001 - the page keeps its other tables
        _degrade.degraded("portfolio.progress")


# ── a push when a verdict changes ────────────────────────────────────────────

def step_changes(memory, readings, now_ts, today, settings):
    """One check. ``(alerts, memory)``: the changes to push now and the memory
    to carry (a new dict). PURE.

    ``readings`` are ``[{"trade", "verdict", "detail", "tone"}]``. Per trade
    the memory holds ``verdict`` (the last one confirmed), ``pending`` and
    ``since`` (a different verdict and the epoch second it has held from),
    ``sent`` (``{verdict: day}``) and ``seen`` (the last day it was open). An
    alert's ``was`` is None for a trade first seen in a :data:`FIRST_SIGHT`
    verdict.
    """
    alerts, out = [], {}
    wanted = set(settings["notify_verdicts"])
    for r in readings:
        trade, verdict = r["trade"], r["verdict"]
        mem = dict(memory.get(trade["key"]) or {})
        sent = {v: d for v, d in (mem.get("sent") or {}).items() if d == today}
        known, pending, since = mem.get("verdict"), mem.get("pending"), mem.get("since")
        if verdict == "No price":
            pending = since = None                      # no reading: nothing moves
        elif known is None and not (verdict in FIRST_SIGHT and verdict in wanted):
            known, pending, since = verdict, None, None  # first sight: the baseline
        elif verdict == known:
            pending = since = None
        else:
            if pending != verdict or since is None:
                pending, since = verdict, now_ts
            if now_ts - since >= settings["notify_hold_sec"]:
                if verdict in wanted and verdict not in sent:
                    sent[verdict] = today
                    alerts.append({**r, "was": known})
                known, pending, since = verdict, None, None
        out[trade["key"]] = {"verdict": known, "pending": pending, "since": since,
                             "sent": sent, "seen": today}
    for key, mem in memory.items():
        if key not in out and stop_alerts._days_between(
                mem.get("seen"), today) <= stop_alerts.FORGET_DAYS:
            out[key] = {**mem, "pending": None, "since": None}
    return alerts, out


def change_message(alert) -> tuple:
    """``(title, lines)`` for one changed verdict. The alias, never a number."""
    trade = alert["trade"]
    count = trade["contracts"]
    count = f"{count:.0f}" if count == int(count) else f"{count:.2f}"
    was = "when first seen" if alert["was"] is None else f"was {alert['was']}"
    return (f"{trade['underlying']} {trade['label']}: {alert['verdict']} ({was})", [
                f"{trade['account']}: {trade['underlying']} {trade['expiry']} "
                f"{trade['strikes']} {trade['label']}, {count} "
                f"{'contract' if count == '1' else 'contracts'}",
                alert["detail"],
                "A notice only: nothing was sent to Schwab.",
            ])


def send_change(alert, *, config=None) -> list:
    title, lines = change_message(alert)
    return stop_alerts.push(CATEGORY, title, lines,
                            _COLOR.get(alert.get("tone"), _COLOR["flat"]), config=config)


def _stored(memory) -> dict:
    return {k: {f: m.get(f) for f in ("verdict", "sent", "seen")}
            for k, m in memory.items()}


class Notifier:
    """The memory between checks, and the function the scheduler calls."""

    def __init__(self, path=None, sender=send_change, monitor=None):
        self._path = path
        self._sender = sender
        self._monitor = monitor
        self._memory = None
        self._written = None

    def cycle(self, state, now=None) -> list:
        """One check of ``state``'s watched accounts; the changes pushed.
        Never raises."""
        try:
            return self._cycle(state, now)
        except Exception:  # noqa: BLE001 - must not stop the publish loop
            _degrade.degraded("portfolio.progress_notify")
            return []

    def _cycle(self, state, now):
        settings = portfolio_config.progress()
        now = now or _dt.datetime.now(_mc.CT)
        if not settings["enabled"] or not settings["notify"] \
                or not _mc.is_session_open(now):
            return []
        with state.lock:
            model = state.raw_model
            live = state.proxy_up
        if not live or "accounts" not in model:
            return []
        today = now.date().isoformat()
        stop_settings = portfolio_config.stop_alerts()
        monitor = self._monitor or stop_alerts.MONITOR
        tos = tos_order_config.settings()
        readings = []
        for trade in stop_alerts.watched_trades(model["accounts"],
                                                stop_settings["skip"], today):
            if monitor.ended(trade):
                continue     # sold: only the next read of the positions will say so
            if not monitor.stops_known(trade, stop_settings):
                continue     # its stop would be a guess: a change could be the guess's
            verdict = read_trade(trade, today, settings, tos,
                                 lambda t: monitor.stop_of(t, stop_settings))
            readings.append({"trade": trade, **verdict})
        with _IO_LOCK:
            if self._memory is None:
                self._memory = _load(self._path)
            alerts, self._memory = step_changes(self._memory, readings,
                                                now.timestamp(), today, settings)
            stored = _stored(self._memory)
            if stored != self._written:
                # Before the sends: a crash between loses one notice, never repeats one.
                _save(stored, self._path)
                self._written = stored
        for alert in alerts:
            self._sender(alert)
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
