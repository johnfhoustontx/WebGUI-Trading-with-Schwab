"""Model Health: how often the app's stated chances came true, and whether the
inputs they read have drifted -> ``cache:options:model_health`` and a dated
report under ``services/options_svc/data/model_health/<date>/report.md``.

It ONLY reports. Nothing here changes a chance, a rule or another page.
Design: docs/plans/2026-11-14-model-health-design.md.

The models, each scored against the usual rate (a group's win share on earlier
days) over the same rows, each day counting once:

* ``scalp_morning`` / ``scalp_intraday``: the chance each Opening Scalp call
  froze for each of its four trades, joined to the study's outcome for that
  trade at the current ``iv_scale``. The four trades are pooled into one row;
  the usual rate is per symbol and trade (and block, for the 15-minute calls).
  Beside it, the latest weekly refit's own out-of-sample result.
* ``signals_<scanner_type>``: the captured signals' delta-implied win rate
  (``1 - |entry delta|``) against whether the signal closed with R above 0.

Beside them, five shadow scores against their own baselines: ``range``
(``range_forecast``), ``exit`` (``exit_chance``: an open capture's chance of
still reaching its target, against the distance it has travelled), ``entry``
(``entry_chance``: a signal's or an idea's chance at entry of reaching its profit
line first, against the usual rate and against the entry score alone), ``stated``
(``stated_chance``: each stated chance against the event it is about, and whether
a learned correction would have been closer; scores only) and
``alerts`` (``alert_quality``: how often each flow alert type was followed by a
wider range than usual, against the same symbol's other times that day).

Runs as the last step of the 16:20 scalp branch (``scheduler``) and on the
``model_health_rebuild`` command. Imports nothing from ``compute``.
"""
import datetime as _dt
import json
import logging
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from repo_paths import MODEL_HEALTH_DIR
from shared import model_health_config as cfg
from shared import scalp_config
from shared.calibration import priced_win_rate, r_multiple
from shared.ml import baselines, metrics
from shared.numeric import finite

from services import _degrade
from services.options_svc import (alert_quality, entry_chance, exit_chance, range_forecast, range_live,
                                  scalp_store, scalp_study, stated_chance)

log = logging.getLogger("options_svc.model_health")

CACHE_KEY = "cache:options:model_health"
MORNING_SLOT = "08:36"
#: The scanner types scored, in page order. Another type found in the store is
#: appended after these.
SIGNAL_TYPES = ("0DTE", "SWING", "INCOME")
#: The inputs of a captured signal whose drift is read.
SIGNAL_INPUTS = ("entry_iv_rank", "entry_short_delta", "entry_score", "dte_at_entry")

LABELS = {"scalp_morning": "08:36 scalp chance",
          "scalp_intraday": "15-minute scalp chance"}
NOTES = {
    "scalp": "The four trades of each call pooled; the usual rate is per symbol "
             "and trade.",
    "signals": "The chance is the short strike's delta, which states the odds of "
               "expiring out of the money; the app closes trades earlier, at a "
               "target or a stop, so part of any gap is that difference. Many "
               "captured signals from September to November 2026 were also cut by "
               "the time stop on their first mark.",
}


@dataclass
class Row:
    """One stated chance and what happened. ``group`` names its usual-rate group."""
    day: str
    slot: str
    group: tuple
    p: float
    y: int
    weight: float
    usual: float


# ── the verdict ─────────────────────────────────────────────────────────────
def verdict(days, min_days, diff) -> str:
    """``no_data`` / ``too_few_days`` / ``beats`` / ``does_not_beat`` /
    ``matches``, in that order of checking. ``diff`` is the day-clustered
    interval of model loss minus usual loss: negative means the model was closer."""
    if not days or diff is None:
        return "no_data"
    if days < min_days:
        return "too_few_days"
    if diff["hi"] < 0:
        return "beats"
    if diff["lo"] > 0:
        return "does_not_beat"
    return "matches"


# ── the scalp adapters ──────────────────────────────────────────────────────
def _weights(keys):
    """``1 / count`` of each key, so each key's rows sum to one."""
    count = defaultdict(int)
    for k in keys:
        count[k] += 1
    return [1.0 / count[k] for k in keys]


def scalp_rows(kind, db_path=None):
    """``(rows, inputs)`` for ``kind`` (``"morning"`` or ``"intraday"``).

    ``rows`` are the live calls' chances joined to their outcomes, each with the
    usual rate of its group over the study's FULL outcome history (earlier days
    only); a row whose group has no earlier day is left out. ``inputs`` is one
    ``(day, {factor: reading})`` per live call, for drift."""
    scale = scalp_study._scale_key(scalp_config.iv_scale())
    conn = scalp_store.connect(db_path)
    try:
        if kind == "morning":
            outcome_rows = conn.execute(
                "SELECT day, ?, symbol, role, result FROM outcomes "
                "WHERE interval = ? AND iv_scale = ?",
                (MORNING_SLOT, scalp_study.VERDICT_INTERVAL, scale)).fetchall()
            calls = conn.execute(
                "SELECT day, ?, symbol, json FROM calls", (MORNING_SLOT,)).fetchall()
        else:
            outcome_rows = conn.execute(
                "SELECT day, slot, symbol, role, result FROM intraday_outcomes "
                "WHERE iv_scale = ?", (scale,)).fetchall()
            calls = conn.execute(
                "SELECT day, slot, symbol, json FROM intraday_calls").fetchall()
    finally:
        conn.close()

    # The usual rate over every labelled outcome.
    labelled = {}
    for day, slot, symbol, role, result in outcome_rows:
        win = scalp_study._label(result)
        if win is not None:
            labelled[(day, slot, symbol, role)] = win
    keys = sorted(labelled)
    blocks = {}

    def group(slot, symbol, role):
        if kind == "morning":
            return (symbol, role)
        if slot not in blocks:
            blocks[slot] = scalp_config.intraday_block(slot)
        return (symbol, role, blocks[slot])

    usual = baselines.usual_rates(
        [group(k[1], k[2], k[3]) for k in keys], [k[0] for k in keys],
        [labelled[k] for k in keys], _weights([(k[0], k[2], k[3]) for k in keys]))
    usual_of = dict(zip(keys, usual))

    found, inputs = [], []
    for day, slot, symbol, body in sorted(calls):
        try:
            chance = (json.loads(body) or {}).get("chance")
        except (TypeError, ValueError):
            continue
        if not isinstance(chance, dict):
            continue
        by_role = chance.get("by_role")
        if not isinstance(by_role, dict):
            continue
        readings = {}
        for push in chance.get("pushes") or ():
            if isinstance(push, dict) and isinstance(push.get("factor"), str):
                readings[push["factor"]] = finite(push.get("reading"))
        inputs.append((day, readings))
        for role, p in sorted(by_role.items()):
            p = finite(p)
            key = (day, slot, symbol, role)
            if p is None or not 0.0 <= p <= 1.0 or key not in labelled \
                    or usual_of.get(key) is None:
                continue
            found.append((key, p))
    weights = _weights([(k[0], k[2], k[3]) for k, _p in found])
    rows = [Row(day=k[0], slot=k[1], group=group(k[1], k[2], k[3]), p=p,
                y=labelled[k], weight=w, usual=usual_of[k])
            for (k, p), w in zip(found, weights)]
    return rows, inputs


def history_row(models, kind):
    """The latest weekly refit's out-of-sample result for ``kind``, its trades
    pooled by their row counts; ``None`` when no trade was scored."""
    scored = []
    for (k, _role), body in (models or {}).items():
        if k != kind or not isinstance(body, dict):
            continue
        wf = body.get("walk_forward") or {}
        brier, usual = finite(wf.get("brier")), finite(wf.get("brier_usual"))
        n = finite(body.get("rows"))
        if brier is None or usual is None or not n or n <= 0:
            continue
        scored.append((n, brier, usual, bool(wf.get("beats_usual")),
                       int(wf.get("weeks") or 0), int(body.get("n_days") or 0)))
    if not scored:
        return None
    total = sum(s[0] for s in scored)
    brier = sum(s[0] * s[1] for s in scored) / total
    usual = sum(s[0] * s[2] for s in scored) / total
    beat = sum(1 for s in scored if s[3])
    if beat == len(scored) == 4:
        word = "beats"
    elif brier > usual:
        word = "does_not_beat"
    else:
        word = "matches"
    return {"verdict": word, "brier": brier, "brier_usual": usual,
            "weeks": max(s[4] for s in scored), "days": max(s[5] for s in scored),
            "beat_trades": beat, "trades": len(scored)}


# ── the signal adapter ──────────────────────────────────────────────────────
def _load_signal_rows(db_path=None):
    """Closed captured signals (tracked rows and out-of-session captures left
    out), from the reader ``cache:options:calibration`` already uses."""
    from tools.signal_calibration import DEFAULT_DB, load_rows
    return load_rows(db_path or DEFAULT_DB)


def signal_rows(raw):
    """``{scanner_type: (rows, inputs)}`` from closed-signal dicts."""
    by_type = defaultdict(list)
    for r in raw or ():
        if not isinstance(r, dict) or not r.get("first_seen_date"):
            continue
        rv = r_multiple(r.get("realized_pnl"), r.get("entry_max_loss"))
        if rv is None:
            continue
        by_type[str(r.get("scanner_type") or "")].append((r, 1 if rv > 0 else 0))
    out = {}
    for kind, items in by_type.items():
        items.sort(key=lambda t: str(t[0]["first_seen_date"]))
        days = [str(r["first_seen_date"]) for r, _y in items]
        weights = _weights(days)
        usual = baselines.usual_rates([kind] * len(items), days,
                                      [y for _r, y in items], weights)
        rows, inputs = [], []
        for (r, y), day, u in zip(items, days, usual):
            inputs.append((day, {k: finite(r.get(k)) for k in SIGNAL_INPUTS}))
            p = priced_win_rate(r.get("entry_short_delta"), r.get("strategy"))
            if p is None or u is None:
                continue
            rows.append(Row(day=day, slot="", group=(kind,), p=p, y=y, weight=0.0,
                            usual=u))
        for row, w in zip(rows, _weights([row.day for row in rows])):
            row.weight = w
        out[kind] = (rows, inputs)
    return out


# ── drift ───────────────────────────────────────────────────────────────────
def _sessions_of(name, by_day, recent_days):
    """``({session: [values]}, reference sessions)`` of the input ``name``, over the
    sessions that had it. A call that carried other inputs but not this one was made
    by a model without it, which is not a reading that went missing, so it is left
    out. A session whose calls carried nothing at all counts as missing from the
    input's first session on. ``None`` when a recent session did not have it."""
    carried = {day for day, calls in by_day.items() if any(name in r for r in calls)}
    if not carried:
        return None
    first = min(carried)
    had = {day for day, calls in by_day.items()
           if day in carried or (day > first and not any(calls))}
    if not recent_days <= had:
        return None
    return ({day: [r.get(name) for r in by_day[day] if name in r or not r]
             for day in had}, len(had - recent_days))


def drift(inputs):
    """``(status, flagged)``: the worst band across inputs (``steady``,
    ``moved``, ``shifted``) or ``too_little_history``, and the moved and shifted
    inputs, worst first. The recent window is the last ``recent_sessions``
    sessions; the reference is every session before it. An input is judged only over
    the sessions whose model had it (``_sessions_of``): one a refit added is not
    judged until it has ``min_reference_sessions`` of its own before the recent
    window, and one a refit dropped is not judged. An input is flagged only when its index
    reaches ``psi_moved`` AND a shuffle of whole sessions moved that far in
    fewer than ``drift_p`` of the draws: with a handful of recent sessions the
    index alone is mostly sampling noise."""
    recent_n, min_ref = cfg.recent_sessions(), cfg.min_reference_sessions()
    sessions = sorted({day for day, _r in inputs})
    if len(sessions) < recent_n + min_ref:
        return "too_little_history", []
    recent_days = set(sessions[-recent_n:])
    names = sorted({k for day, r in inputs if day not in recent_days for k in r})
    moved, shifted = cfg.psi_moved(), cfg.psi_shifted()
    n_perm, p_max = cfg.drift_permutations(), cfg.drift_p()
    flagged = []
    by_day = defaultdict(list)
    for day, r in inputs:
        by_day[day].append(r)
    for name in names:
        had = _sessions_of(name, by_day, recent_days)
        if had is None or had[1] < min_ref:
            continue
        out = metrics.psi_by_session(had[0], recent_n, n_perm=n_perm, seed=0)
        if out is None:
            continue
        value = out["psi"]
        if value is None or value < moved or out["p"] >= p_max:
            continue
        flagged.append({"input": name, "psi": value, "p": out["p"],
                        "band": "shifted" if value >= shifted else "moved",
                        "missing_before": out["missing_before"],
                        "missing_after": out["missing_after"]})
    flagged.sort(key=lambda f: (-f["psi"], f["input"]))
    if any(f["band"] == "shifted" for f in flagged):
        return "shifted", flagged
    return ("moved" if flagged else "steady"), flagged


# ── scoring and the payload ─────────────────────────────────────────────────
def score(key, label, rows, inputs, note=None, history=None) -> dict:
    """One model's entry in the payload."""
    p = [r.p for r in rows]
    y = [r.y for r in rows]
    w = [r.weight for r in rows]
    days = len({r.day for r in rows})
    diff = None
    if rows:
        diff = metrics.day_bootstrap_diff(
            [(r.p - r.y) ** 2 for r in rows], [(r.usual - r.y) ** 2 for r in rows],
            [r.day for r in rows], w, n_boot=cfg.bootstrap_draws())
    status, flagged = drift(inputs)
    return {"key": key, "label": label, "verdict": verdict(days, cfg.min_days(), diff),
            "days": days, "min_days": cfg.min_days(), "rows": len(rows),
            "brier": metrics.brier(p, y, w),
            "brier_usual": metrics.brier([r.usual for r in rows], y, w),
            "diff": diff, "reliability": metrics.reliability(p, y, w),
            "drift_status": status, "drift": flagged, "note": note,
            "history": history,
            "last_day": max((r.day for r in rows), default=None)}


def range_entries(scalp_db=None):
    """The range forecast's rows for the page: ``None`` when it is switched off
    or failed (counted as ``options.range_forecast``), else one dict per
    (symbol, horizon) with both verdicts and the symbol's drift."""
    if not cfg.range_enabled():
        return None
    try:
        raw = range_forecast.evaluate(scalp_db)
    except Exception:
        _degrade.degraded("options.range_forecast", detail="evaluate")
        return None
    min_days = cfg.range_min_days()
    # What the live forecast really said, against what followed. Its own guard:
    # a failure here leaves the nightly rows as they are, with no live figures.
    try:
        live = range_live.evaluate(scalp_db)
    except Exception:
        _degrade.degraded("options.range_live", detail="evaluate")
        live = {}
    drift_by_symbol = {}
    out = []
    for e in raw:
        inputs = e.pop("inputs")
        if e["symbol"] not in drift_by_symbol:
            drift_by_symbol[e["symbol"]] = drift(inputs)
        status, flagged = drift_by_symbol[e["symbol"]]
        said = live.get((e["symbol"], e["horizon"]))
        if said:
            said = {**said,
                    "verdict_yardstick": verdict(said["days"], min_days,
                                                 said["diff_yardstick"]),
                    "verdict_implied": verdict(said["days"], min_days,
                                               said["diff_implied"])}
        out.append({**e, "min_days": min_days, "live": said,
                    "verdict_yardstick": verdict(e["days"], min_days, e["diff_yardstick"]),
                    "verdict_implied": verdict(e["days"], min_days, e["diff_implied"]),
                    "drift_status": status, "drift": flagged})
    return out


def exit_entries(signals_db=None):
    """The exit chance's rows for the page: ``None`` when it is switched off or
    failed (counted as ``options.exit_chance``), else one dict per scanner type
    with its verdict against the distance baseline and its drift."""
    if not cfg.exit_enabled():
        return None
    try:
        raw = exit_chance.evaluate(signals_db)
    except Exception:
        _degrade.degraded("options.exit_chance", detail="evaluate")
        return None
    min_days = cfg.exit_min_days()
    out = []
    for e in raw:
        inputs = e.pop("inputs")
        word = verdict(e["days"], min_days, e["diff"])
        if word == "no_data" and inputs:
            # Trades exist but none could be scored yet: not enough closed
            # history before them, which is "too few days", not "no results".
            word = "too_few_days"
        status, flagged = drift(inputs)
        out.append({**e, "min_days": min_days, "verdict": word,
                    "drift_status": status, "drift": flagged})
    return out


def entry_entries(signals_db=None):
    """The entry chance's rows for the page: ``None`` when it is switched off or
    failed (counted as ``options.entry_chance``), else one dict per population
    with a verdict against each of its two baselines and its drift."""
    if not cfg.entry_enabled():
        return None
    try:
        raw = entry_chance.evaluate(signals_db)
    except Exception:
        _degrade.degraded("options.entry_chance", detail="evaluate")
        return None
    min_days = cfg.entry_min_days()

    def word(e, diff):
        # A population is only listed when it has labelled trades, so none
        # scored yet is too little history before them, never "no results".
        said = verdict(e["days"], min_days, diff)
        return "too_few_days" if said == "no_data" else said

    out = []
    for e in raw:
        status, flagged = drift(e.pop("inputs"))
        out.append({**e, "min_days": min_days,
                    "verdict_usual": word(e, e["diff_usual"]),
                    "verdict_score": word(e, e["diff_score"]),
                    "drift_status": status, "drift": flagged})
    return out


def stated_entries(scalp, signals_db=None, scalp_db=None):
    """The stated chances' rows for the page: ``None`` when switched off or failed
    (counted as ``options.stated_chance``), else one dict per population with the
    correction's verdict against the chance as stated and against the usual rate.
    ``scalp`` is ``{model key: [Row]}``. Scores only, never a corrected chance."""
    if not cfg.stated_enabled():
        return None
    try:
        raw = stated_chance.evaluate(
            {key: [stated_chance.Row(r.day, r.day, r.p, r.y) for r in rows_]
             for key, rows_ in scalp.items()}, signals_db=signals_db, scalp_db=scalp_db)
    except Exception:
        _degrade.degraded("options.stated_chance", detail="evaluate")
        return None
    min_days = cfg.stated_min_days()

    def word(e, diff):
        said = verdict(e["days"], min_days, diff)
        return "too_few_days" if said == "no_data" else said

    return [{**e, "min_days": min_days, "verdict_stated": word(e, e["diff_stated"]),
             "verdict_usual": word(e, e["diff_usual"])} for e in raw]


#: The page's words for each alert type (mirrored on the Model Health page).
ALERT_WORDS = {"uoa": "Unusual activity", "big_delta": "Big delta",
               "hiro_surge": "HIRO surge", "hiro_flip": "HIRO flip",
               "crossover": "Premium crossover", "gamma_flip": "Gamma flip"}
#: A population the scanner types do not name (mirrored on the page).
ENTRY_WORDS = {entry_chance.IDEAS: "Trade ideas"}
#: What each stated chance claims (mirrored on the page).
STATED_WORDS = {"scalp_morning": "08:36 scalp, target reached",
                "scalp_intraday": "15-minute scalp, target reached",
                "SWING": "Swing, finished out of the money",
                "0DTE": "0-DTE, finished out of the money",
                "INCOME": "Income, finished out of the money",
                entry_chance.IDEAS: "Trade ideas, at expiration"}
DROP_WORDS = {"horizon": "too late in the session", "history": "too early in the record",
              "price": "with no price", "base": "with no other time that day"}


def alert_entries(log_db=None, archive_db=None):
    """Alert quality's rows for the page: ``None`` when it is switched off or
    failed (counted as ``options.alert_quality``), else one dict per alert type
    with its verdict against the same symbol's other times that day."""
    if not cfg.alerts_enabled():
        return None
    try:
        raw = alert_quality.evaluate(log_path=log_db, archive_path=archive_db)
    except Exception:
        _degrade.degraded("options.alert_quality", detail="evaluate")
        return None
    min_days = cfg.alerts_min_days()
    out = []
    for e in raw:
        word = verdict(e["days"], min_days, e["diff"])
        if word == "no_data" and e.get("logged"):
            # Alerts are recorded but none can be scored yet (too little archive
            # before them): "too few days", not "no results".
            word = "too_few_days"
        out.append({**e, "min_days": min_days, "verdict": word})
    return out


def dropped_text(entry) -> str:
    """``"3 too late in the session, 1 with no price"``; empty when none."""
    d = (entry or {}).get("dropped") or {}
    return ", ".join(f"{d[k]} {w}" for k, w in DROP_WORDS.items() if d.get(k))


def build(scalp_db=None, signals_db=None, log_db=None, archive_db=None) -> dict:
    """The payload. Raises on an unreadable store (``run`` counts it); has no
    wall-clock field, so an unchanged rerun publishes nothing new."""
    latest = scalp_store.latest_prob_models(db_path=scalp_db) or {}
    stored = latest.get("models") or {}
    models, scalp = [], {}
    for kind, key in (("morning", "scalp_morning"), ("intraday", "scalp_intraday")):
        rows, inputs = scalp_rows(kind, scalp_db)
        scalp[key] = rows
        models.append(score(key, LABELS[key], rows, inputs, NOTES["scalp"],
                            history_row(stored, kind)))
    by_type = signal_rows(_load_signal_rows(signals_db))
    order = [t for t in SIGNAL_TYPES if t in by_type] + sorted(
        t for t in by_type if t not in SIGNAL_TYPES)
    for kind in order:
        rows, inputs = by_type[kind]
        if not rows:
            continue
        models.append(score(f"signals_{kind}", f"Delta win rate · {kind or 'unknown'}",
                            rows, inputs, NOTES["signals"]))
    last = [m.pop("last_day") for m in models]
    ranges = range_entries(scalp_db)
    last += [e.pop("last_day", None) for e in ranges or ()]
    exits = exit_entries(signals_db)
    last += [e.pop("last_day", None) for e in exits or ()]
    entries = entry_entries(signals_db)
    last += [e.pop("last_day", None) for e in entries or ()]
    stated = stated_entries(scalp, signals_db, scalp_db)
    last += [e.pop("last_day", None) for e in stated or ()]
    alerts = alert_entries(log_db, archive_db)
    last += [e.pop("last_day", None) for e in alerts or ()]
    return {"data_date": max((d for d in last if d), default=None), "models": models,
            "range": ranges, "exit": exits, "entry": entries, "stated": stated,
            "alerts": alerts}


# ── the report file ─────────────────────────────────────────────────────────
WORDS = {"beats": "Beats the usual rate", "matches": "Matches the usual rate",
         "does_not_beat": "Does not beat the usual rate",
         "too_few_days": "Too few days", "no_data": "No results yet"}


def _f(v, places=3):
    return "-" if v is None else f"{v:.{places}f}"


def report_markdown(payload) -> str:
    """The report: every number the page shows, as Markdown."""
    lines = [f"# Model Health, data to {payload.get('data_date') or 'no results'}", "",
             "Report only: nothing here changes a chance, a rule or a page.", "",
             "| Model | Verdict | Brier | Usual | Difference (95%) | Days | Drift |",
             "|---|---|---|---|---|---|---|"]
    for m in payload.get("models") or ():
        word = WORDS.get(m["verdict"], m["verdict"])
        if m["verdict"] == "too_few_days":
            word = f"{word} ({m['days']} of {m['min_days']})"
        d = m.get("diff")
        span = "-" if not d else f"{_f(d['mean'])} ({_f(d['lo'])} to {_f(d['hi'])})"
        lines.append(f"| {m['label']} | {word} | {_f(m['brier'])} | "
                     f"{_f(m['brier_usual'])} | {span} | {m['days']} | "
                     f"{m['drift_status']} |")
        h = m.get("history")
        if h:
            lines.append(f"| {m['label']}, weekly refit history | "
                         f"{WORDS[h['verdict']]} ({h['beat_trades']} of {h['trades']} "
                         f"trades) | {_f(h['brier'])} | {_f(h['brier_usual'])} | - | "
                         f"{h['days']} ({h['weeks']} weeks) | - |")
    for m in payload.get("models") or ():
        lines += ["", f"## {m['label']}", ""]
        if m.get("note"):
            lines += [m["note"], ""]
        lines += ["| Chance said | Mean said | Happened | Rows |", "|---|---|---|---|"]
        for lo, hi, mean_p, rate, n in m["reliability"]:
            if n:
                lines.append(f"| {lo:.0%} to {hi:.0%} | {_f(mean_p, 2)} | "
                             f"{_f(rate, 2)} | {n} |")
        if m["drift"]:
            lines += ["", "Inputs that moved:", ""]
            for f in m["drift"]:
                lines.append(f"- {f['input']}: {f['band']}, PSI {_f(f['psi'], 2)} "
                             f"(chance {_f(f.get('p'), 3)}); "
                             f"no reading {_f(f['missing_before'], 2)} -> "
                             f"{_f(f['missing_after'], 2)}")
    ranges = payload.get("range")
    if ranges:
        lines += ["", "## Range forecast (shadow)", "",
                  "Pinball loss of the 10th, 50th and 90th percentiles of the log "
                  "range still to come; a negative difference means the forecast "
                  "was closer. Nothing uses it.", "",
                  "| Symbol | Horizon | Loss | vs realised volatility | vs implied move "
                  "| Inside 10-90 | Days | Drift |", "|---|---|---|---|---|---|---|---|"]
        for e in ranges:
            h = "rest of session" if e["horizon"] == 0 else f"{e['horizon']} min"
            short = {k: v.replace(" the usual rate", "") for k, v in WORDS.items()}
            dy, di = e.get("diff_yardstick") or {}, e.get("diff_implied") or {}
            lines.append(
                f"| {e['symbol']} | {h} | {_f(e.get('loss'), 4)} | "
                f"{short[e['verdict_yardstick']]} {_f(dy.get('mean'), 4)} "
                f"({_f(dy.get('lo'), 4)} to {_f(dy.get('hi'), 4)}) | "
                f"{short[e['verdict_implied']]} {_f(di.get('mean'), 4)} "
                f"({_f(di.get('lo'), 4)} to {_f(di.get('hi'), 4)}) | "
                f"{_f(e.get('coverage'), 2)} | {e['days']} | {e['drift_status']} |")
        said = [e for e in ranges if e.get("live")]
        if said:
            lines += ["", "### Said live", "",
                      "The forecasts made during the session, as they were said, "
                      "against the range that followed.", "",
                      "| Symbol | Horizon | Loss | vs realised volatility | vs implied move "
                      "| Inside 10-90 | Days |", "|---|---|---|---|---|---|---|"]
            for e in said:
                v = e["live"]
                h = "rest of session" if e["horizon"] == 0 else f"{e['horizon']} min"
                dy, di = v.get("diff_yardstick") or {}, v.get("diff_implied") or {}
                lines.append(
                    f"| {e['symbol']} | {h} | {_f(v.get('loss'), 4)} | "
                    f"{short[v['verdict_yardstick']]} {_f(dy.get('mean'), 4)} "
                    f"({_f(dy.get('lo'), 4)} to {_f(dy.get('hi'), 4)}) | "
                    f"{short[v['verdict_implied']]} {_f(di.get('mean'), 4)} "
                    f"({_f(di.get('lo'), 4)} to {_f(di.get('hi'), 4)}) | "
                    f"{_f(v.get('coverage'), 2)} | {v['days']} |")
    exits = payload.get("exit")
    if exits:
        short = {k: v.replace(" the usual rate", "") for k, v in WORDS.items()}
        lines += ["", "## Exit chance (shadow)", "",
                  "At each mark of a closed captured credit signal, the chance it still "
                  "reaches its profit line before its loss line, against the rate by "
                  "how far it had already travelled. Every trade is judged by one fixed "
                  "rule ([replay] in config/model_health.toml). A negative difference "
                  "means the model was closer. Nothing uses it.", "",
                  "| Type | Verdict vs distance | Brier | Distance | Difference (95%) "
                  "| Rows | Trades | Days | Drift |",
                  "|---|---|---|---|---|---|---|---|---|"]
        for e in exits:
            word = short.get(e["verdict"], e["verdict"])
            if e["verdict"] == "too_few_days":
                word = f"{word} ({e['days']} of {e['min_days']})"
            d = e.get("diff")
            span = "-" if not d else f"{_f(d['mean'])} ({_f(d['lo'])} to {_f(d['hi'])})"
            lines.append(f"| {e['type']} | {word} | {_f(e.get('brier'))} | "
                         f"{_f(e.get('brier_distance'))} | {span} | {e['rows']} | "
                         f"{e['trades']} | {e['days']} | {e['drift_status']} |")
    entries = payload.get("entry")
    if entries:
        short = {k: v.replace(" the usual rate", "") for k, v in WORDS.items()}
        lines += ["", "## Entry chance (shadow)", "",
                  "From what was known at entry, the chance a trade reached its profit "
                  "line before its loss line, against the usual win rate and against "
                  "the app's own score alone, all learned on earlier trades. A negative "
                  "difference means the model was closer. Nothing uses it.", "",
                  "| Trades | vs usual rate | vs score alone | Difference, usual (95%) "
                  "| Difference, score (95%) | Brier | Usual | Score | Won | Scored "
                  "| Days | Drift |",
                  "|---|---|---|---|---|---|---|---|---|---|---|---|"]
        for e in entries:
            def said(word):
                text = short.get(word, word)
                return (f"{text} ({e['days']} of {e['min_days']})"
                        if word == "too_few_days" else text)

            def span(d):
                return ("-" if not d else
                        f"{_f(d['mean'])} ({_f(d['lo'])} to {_f(d['hi'])})")
            lines.append(
                f"| {ENTRY_WORDS.get(e['type'], e['type'])} | {said(e['verdict_usual'])} | "
                f"{said(e['verdict_score'])} | {span(e.get('diff_usual'))} | "
                f"{span(e.get('diff_score'))} | {_f(e.get('brier'))} | "
                f"{_f(e.get('brier_usual'))} | {_f(e.get('brier_score'))} | "
                f"{e['wins']} of {e['trades_known']} | {e['trades']} | {e['days']} | "
                f"{e['drift_status']} |")
    stated = payload.get("stated")
    if stated:
        short = {k: v.replace(" the usual rate", "") for k, v in WORDS.items()}
        lines += ["", "## Stated chances (shadow)", "",
                  "Each chance the app states, against the event it is about, and "
                  "whether a correction learned on earlier trades would have been "
                  "closer. A negative difference means the correction was closer. No "
                  "chance on any page changes.", "",
                  "| Chance | Said | Happened | Correction vs stated | Difference, "
                  "stated (95%) | Correction vs usual rate | Difference, usual (95%) "
                  "| Trades | Days |", "|---|---|---|---|---|---|---|---|---|"]
        for e in stated:
            def told(word):
                text = short.get(word, word)
                return (f"{text} ({e['days']} of {e['min_days']})"
                        if word == "too_few_days" else text)

            def band(d):
                return ("-" if not d else
                        f"{_f(d['mean'])} ({_f(d['lo'])} to {_f(d['hi'])})")
            lines.append(
                f"| {STATED_WORDS.get(e['type'], e['type'])} | {e['said']:.0%} | "
                f"{e['happened']:.0%} | {told(e['verdict_stated'])} | "
                f"{band(e.get('diff_stated'))} | {told(e['verdict_usual'])} | "
                f"{band(e.get('diff_usual'))} | {e['trades_known']} | {e['days']} |")
    alerts = payload.get("alerts")
    if alerts:
        short = {k: v.replace(" the usual rate", "") for k, v in WORDS.items()}
        lines += ["", "## Alert quality (shadow)", "",
                  "For each flow alert type, how often the next half hour ran wider "
                  "than that symbol's usual range at that time of day (the median of "
                  "earlier sessions), against the same symbol's other times that day. "
                  "A positive difference means the alert was followed by a wider range "
                  "more often. Nothing uses it.", "",
                  "| Alert | Verdict | Wider after the alert | Wider at other times "
                  "| Difference (95%) | Alerts | Days | Left out |",
                  "|---|---|---|---|---|---|---|---|"]
        for e in alerts:
            word = short.get(e["verdict"], e["verdict"])
            if e["verdict"] == "too_few_days":
                word = f"{word} ({e['days']} of {e['min_days']})"
            d = e.get("diff")
            span = ("-" if not d else
                    f"{_f(-d['mean'])} ({_f(-d['hi'])} to {_f(-d['lo'])})")
            lines.append(f"| {ALERT_WORDS.get(e['type'], e['type'])} | {word} | "
                         f"{_f(e.get('hit_rate'), 2)} | {_f(e.get('base_rate'), 2)} | "
                         f"{span} | {e['alerts']} of {e['logged']} | {e['days']} | "
                         f"{dropped_text(e) or '-'} |")
    return "\n".join(lines) + "\n"


def run(bus, scalp_db=None, signals_db=None, out_dir=None):
    """Build, publish ``cache:options:model_health`` and write the report. On any
    failure nothing is published, the failure is counted and ``None`` returned."""
    try:
        payload = build(scalp_db=scalp_db, signals_db=signals_db)
    except Exception:
        _degrade.degraded("options.model_health", detail="build")
        return None
    bus.cache_set(CACHE_KEY, payload, skip_unchanged=True)
    try:
        folder = Path(out_dir or MODEL_HEALTH_DIR) / (payload["data_date"] or
                                                      _dt.date.today().isoformat())
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "report.md").write_text(report_markdown(payload), encoding="utf-8")
    except Exception:
        _degrade.degraded("options.model_health", detail="report")
    log.info("model health: %d model(s), data to %s", len(payload["models"]),
             payload["data_date"])
    return payload


def nightly(bus):
    """The scheduler's step: ``run`` unless ``[model_health] enabled`` is off."""
    if not cfg.enabled():
        log.info("model health: skipped (enabled = false)")
        return None
    return run(bus)


__all__ = ["CACHE_KEY", "Row", "verdict", "scalp_rows", "history_row", "signal_rows",
           "drift", "score", "range_entries", "build", "report_markdown", "run", "nightly"]
