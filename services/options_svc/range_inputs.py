"""Would another input make the range forecast closer?

The range forecast (``range_forecast``) is refitted with one more group of inputs
and scored against itself without them, on the same rows, each day forecast by
fits on earlier days only. An input group earns its place only by lowering the
loss with a day-clustered interval clear of zero.

A study, run by hand (``tools/range_inputs_report.py``). Nothing here is scheduled,
published or read by the live forecast.

Dealer positioning is not offered yet (:data:`WAITING`): the Gamma Archive is too
short. The declared gamma regime study that reserved those sessions was read on
2026-12-26 (docs/reference/scalp-regime-study.md).

Design: docs/plans/2026-12-26-range-inputs-study-design.md
"""
from __future__ import annotations

import datetime as _dt
import json
from bisect import bisect_left

import numpy as np

import repo_paths
from shared import model_health_config as cfg
from shared.ml import linear, metrics, walkforward
from shared.numeric import parsed_finite

from services.options_svc import range_forecast as rf
from services.options_svc.entry_chance import _read

_SUBS = ("price", "breadth", "sector", "vix")
#: Input groups, tested one at a time.
GROUPS = {
    "Sentiment direction": ("sent_direction",),
    "Sentiment distance from neutral": ("sent_extreme",),
    "Sentiment components": tuple(f"sent_{k}" for k in _SUBS),
}
#: Groups that may not be tested yet, and why.
WAITING = {"Dealer positioning": "waits for about 80 archived sessions "
                                 "(options-scanner/gex_archive_months)"}
#: A reading older than this many calendar days is not "the day before": a long
#: weekend is four (a convention, not a tunable).
MAX_AGE_DAYS = 5


def sentiment(db_path=None) -> dict:
    """``{iso day: inputs}`` from the sentiment stored at each close. A day
    missing any of them is left out."""
    out = {}
    for r in _read(db_path or repo_paths.MARKET_STATE_HISTORY_DB,
                   "SELECT date, direction_score, components FROM market_state"):
        direction = parsed_finite(r["direction_score"])
        try:
            subs = json.loads(r["components"] or "{}").get("sub_scores") or {}
        except (TypeError, ValueError, AttributeError):
            continue
        vals = [parsed_finite(subs.get(k)) for k in _SUBS]
        if direction is None or None in vals:
            continue
        out[r["date"]] = {"sent_direction": direction, "sent_extreme": abs(direction - 50.0),
                          **{f"sent_{k}": v for k, v in zip(_SUBS, vals)}}
    return out


def attach(rows_, by_day) -> list:
    """Copies of the rows with the reading of the last day BEFORE each row's own;
    a row with none within ``MAX_AGE_DAYS`` is left out."""
    days = sorted(by_day)
    out = []
    for r in rows_:
        i = bisect_left(days, r.day)
        if not i:
            continue
        prior = days[i - 1]
        age = _dt.date.fromisoformat(r.day) - _dt.date.fromisoformat(prior)
        if age.days <= MAX_AGE_DAYS:
            out.append(rf.Row(r.day, r.t_min, r.horizon, r.y, {**r.inputs, **by_day[prior]}))
    return out


def compare(rows_, extra, *, min_train_days=None, lam=None, n_boot=None) -> dict:
    """The forecast with ``extra`` against the forecast without it, on one
    horizon's rows. ``diff`` below zero: the added inputs made it closer."""
    min_train = cfg.range_min_train_days() if min_train_days is None else min_train_days
    lam = cfg.range_ridge() if lam is None else lam
    sets = {"base": rf.FORECAST, "with": rf.FORECAST + tuple(extra)}
    cols = {m: np.array([[r.inputs[c] for c in names] for r in rows_])
            for m, names in sets.items()}
    y = np.array([r.y for r in rows_])
    days = [r.day for r in rows_]

    def fit(train):
        w = rf._weights([days[i] for i in train])
        return {m: rf._fit(cols[m][train], y[train], w, lam) for m in sets}

    def predict(fits, i):
        return {m: rf._row_loss([float(linear.predict(model, cols[m][[i]])[0] + q)
                                 for q in resid_q], y[i])
                for m, (model, resid_q) in fits.items()}

    scored, _n = walkforward.walk_forward(len(rows_), days.__getitem__, max(1, min_train),
                                          fit, predict)
    if not scored:
        return {"days": 0, "rows": 0, "loss": None, "loss_base": None, "diff": None}
    d = [days[i] for i, _l in scored]
    w = list(rf._weights(d))
    new, base = ([loss[m] for _i, loss in scored] for m in ("with", "base"))
    total = sum(w)
    return {"days": len(set(d)), "rows": len(scored),
            "loss": sum(a * b for a, b in zip(new, w)) / total,
            "loss_base": sum(a * b for a, b in zip(base, w)) / total,
            "diff": metrics.day_bootstrap_diff(new, base, d, w,
                                               n_boot=n_boot or cfg.bootstrap_draws())}


def evaluate(scalp_db=None, sentiment_db=None) -> list:
    """One entry per (symbol, horizon, input group)."""
    by_day = sentiment(sentiment_db)
    out = []
    for symbol, vix in cfg.range_symbols().items():
        volume = cfg.range_volume_from().get(symbol, symbol)
        rows_ = attach(rf.rows(*(rf.sessions(s, scalp_db) for s in (symbol, vix, volume))),
                       by_day)
        for h in cfg.range_horizons():
            mine = [r for r in rows_ if r.horizon == h]
            for group, extra in GROUPS.items():
                out.append({"symbol": symbol, "horizon": h, "group": group,
                            **compare(mine, extra)})
    return out


__all__ = ["GROUPS", "WAITING", "attach", "compare", "evaluate", "sentiment"]
