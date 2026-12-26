"""The entry chance, scored out of sample: from what was known when a trade was
entered, the chance it reached its profit line before its loss line.

Two kinds of trade, each scored on its own:

* the scanner's captured credit signals (one population per scanner type),
  labelled by the shared replay (``trade_replay`` through ``exit_chance.outcome``);
* the trade ideas (``IDEAS``), whose marks are not stored, only the best one
  (``mfe_pnl``). An idea wins when that best, or its settlement, reached
  ``[entry] idea_target_frac`` of its own target. The Ledger checks the stop
  before it records an exit, so a best reached is a best reached before the stop.

Each is judged against TWO baselines learned on the same earlier trades: the
usual win rate, and the app's own entry score alone. A model that beats the
first and not the second has only relearned the score.

Nothing reads it to decide anything. ``model_health`` turns the raw figures into
verdicts, so this module imports nothing from it, and nothing from ``compute``.
Design: docs/plans/2026-12-26-trade-outcome-models-design.md
"""
from __future__ import annotations

import math
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import repo_paths
from repo_paths import OPTIONS_SCANNER
from shared import model_health_config as cfg
from shared import structures
from shared.ml import metrics
from shared.numeric import parsed_finite

from services.options_svc import exit_chance
from services.options_svc.exit_chance import CENTRAL

IDEAS = "IDEAS"
#: Posted ideas first: a shadow copy of a posted idea is the same trade twice.
IDEA_SOURCES = ("trade_idea", "idea_shadow")
#: How the Ledger's own cycle ends an idea; anything else is a hand close.
IDEA_EXITS = ("STOP", "TARGET", "TRAIL", "EXPIRED")
_SIDE = {"BULL_CALL": 1, "LONG_CALL": 1, "BEAR_PUT": -1, "LONG_PUT": -1}

SIGNAL_INPUTS = ("score", "short_delta", "credit_width", "cushion", "iv_rank",
                 "log_days", "quote_width", "entry_hour", "is_ic", "is_ccs")
IDEA_INPUTS = ("score", "reward_risk", "log_days", "entry_hour", "breadth_with",
               "momentum_with", "is_bear", "is_bull")
#: The one input the second baseline is fitted on.
SCORE_ONLY = ("score",)


@dataclass
class Row:
    day: str
    trade: str
    x: dict
    y: int
    closed: datetime


# ── reading ─────────────────────────────────────────────────────────────────
def _read(path, sql, args=()):
    """Rows as dicts from a store opened read-only; none when it is not there."""
    p = Path(path)
    if not p.exists():
        return []
    conn = sqlite3.connect(f"file:{p.as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute(sql, args)]
    finally:
        conn.close()


def _hour(t) -> float:
    c = t.astimezone(CENTRAL)
    return c.hour + c.minute / 60.0


def _ratio(a, b):
    return a / b if a is not None and b is not None and b > 0 else None


def _log_days(dte):
    return math.log1p(dte) if dte is not None and dte >= 0 else None


def signal_rows(db_path=None) -> dict:
    """``{scanner type: [Row]}`` for the signals the shared replay can label."""
    path = db_path or OPTIONS_SCANNER / "data" / "signals.db"
    facts = {r["signal_id"]: r for r in _read(
        path, "SELECT signal_id, entry_score, entry_credit, width, dte_at_entry, "
              "entry_spread_bid, entry_spread_ask, entry_underlying FROM signals "
              f"WHERE {structures.not_tracked_sql()}")}
    out = {}
    for tr in exit_chance.load(path):
        done = exit_chance.outcome(tr)
        if done is None:
            continue
        f = {k: parsed_finite(v) for k, v in facts[tr.signal_id].items() if k != "signal_id"}
        bid, ask, credit = f["entry_spread_bid"], f["entry_spread_ask"], f["entry_credit"]
        delta = tr.entry_short_delta
        out.setdefault(tr.kind, []).append(Row(
            day=tr.entry_day, trade=tr.signal_id, y=done.y, closed=tr.closed,
            x={"score": f["entry_score"],
               "short_delta": abs(delta) if delta is not None else None,
               "credit_width": _ratio(credit, f["width"]),
               "cushion": exit_chance._cushion(tr.strategy, f["entry_underlying"],
                                               tr.short_strike, tr.call_short),
               "iv_rank": tr.entry_iv_rank, "log_days": _log_days(f["dte_at_entry"]),
               "quote_width": (_ratio(ask - bid, credit)
                               if bid is not None and ask is not None else None),
               "entry_hour": _hour(tr.first_seen),
               "is_ic": 1.0 if tr.strategy == "IC" else 0.0,
               "is_ccs": 1.0 if tr.strategy == "CCS" else 0.0}))
    return out


def load_ideas(db_path=None) -> list:
    """Closed idea trades, as stored."""
    return _read(db_path or OPTIONS_SCANNER / "data" / "trades.db",
                 "SELECT * FROM trades WHERE UPPER(status) != 'OPEN' AND source IN "
                 f"({','.join('?' * len(IDEA_SOURCES))}) ORDER BY entry_time", IDEA_SOURCES)


# ── the ideas ───────────────────────────────────────────────────────────────
def idea_label(row, frac):
    """1, 0, or None when the row cannot be labelled. ``target_pnl`` and
    ``mfe_pnl`` are per contract; ``realized_pnl`` is the whole position's."""
    best, target = parsed_finite(row.get("mfe_pnl")), parsed_finite(row.get("target_pnl"))
    if row.get("exit_reason") not in IDEA_EXITS or best is None or not target or target < 0:
        return None
    pnl, qty = parsed_finite(row.get("realized_pnl")), parsed_finite(row.get("quantity"))
    if pnl is not None and qty is not None and qty > 0:
        best = max(best, pnl / qty)
    return 1 if best >= frac * target else 0


def _prior(days, day):
    """The last of the sorted ``days`` before ``day``: no reading from the entry
    day itself, whose close came after the entry."""
    before = [d for d in days if d < day]
    return before[-1] if before else None


def idea_rows(trades, up_share, percentile, *, frac) -> list:
    """One ``Row`` per idea that can be labelled.

    ``up_share`` is ``{day: share of NYSE volume that rose}`` and ``percentile``
    ``{(day, symbol): momentum percentile}``. An idea entered before the Ledger
    began recording best marks is left out: its early marks went unrecorded, so a
    low best would read as a loss it may not have been."""
    starts = [t for t in (exit_chance._when(r.get("mfe_at")) for r in trades) if t]
    if not starts:
        return []
    began = min(starts)
    up_days, pct_days = sorted(up_share), sorted({d for d, _s in percentile})
    out, seen = [], set()
    for r in sorted(trades, key=lambda r: IDEA_SOURCES.index(r["source"])):
        entered, closed = exit_chance._when(r.get("entry_time")), exit_chance._when(
            r.get("exit_time"))
        if entered is None or closed is None or entered < began:
            continue
        y = idea_label(r, frac)
        day = entered.astimezone(CENTRAL).date().isoformat()
        key = (r.get("symbol"), r.get("strategy"), r.get("expiration"), day)
        if y is None or key in seen:
            continue
        seen.add(key)
        side = _SIDE.get(r.get("strategy"), 0)
        up = up_share.get(_prior(up_days, day))
        pct = percentile.get((_prior(pct_days, day), r.get("symbol")))
        risk = parsed_finite(r.get("max_loss_total"))
        reward = None if r.get("unbounded") else parsed_finite(r.get("max_profit_total"))
        out.append(Row(day=day, trade=r["trade_id"], y=y, closed=closed, x={
            "score": parsed_finite(r.get("idea_score")),
            "reward_risk": _ratio(reward, risk),
            "log_days": _log_days(parsed_finite(r.get("dte_at_entry"))),
            "entry_hour": _hour(entered),
            "breadth_with": None if up is None else side * (up - 0.5) * 2.0,
            "momentum_with": None if pct is None else side * (pct - 50.0) / 50.0,
            "is_bear": 1.0 if side < 0 else 0.0, "is_bull": 1.0 if side > 0 else 0.0}))
    return out


def stored_idea_rows(trades_db=None, breadth_db=None, momentum_db=None) -> list:
    trades = load_ideas(trades_db)
    up = {r["day"]: r["value"] for r in _read(
        breadth_db or repo_paths.BREADTH_DB,
        "SELECT day, value FROM daily WHERE series = 'nyse_up_share' AND value IS NOT NULL")}
    pct = {(r["session_date"], r["symbol"]): r["percentile"] for r in _read(
        momentum_db or repo_paths.MOMENTUM_DB,
        "SELECT session_date, symbol, percentile FROM momentum_scores "
        "WHERE level = 'stock' AND percentile IS NOT NULL")}
    return idea_rows(trades, up, pct, frac=cfg.entry_idea_target_frac())


# ── the walk-forward and its score ──────────────────────────────────────────
def _fit(train, w, penalty, *, inputs, test_day=None):
    return exit_chance._fit(train, w, penalty, inputs=inputs, test_day=test_day)


def walk_forward(rows_, inputs, *, min_train_days=None, penalty=None) -> list:
    """``(row, p_model, p_usual, p_score, weight)`` for every scored row. A day is
    predicted from trades that had CLOSED before it began."""
    min_train = cfg.entry_min_train_days() if min_train_days is None else min_train_days
    lam = cfg.entry_penalty() if penalty is None else penalty
    weights = exit_chance._weights(rows_)
    out = []
    for day in sorted({r.day for r in rows_}):
        start = exit_chance._day_start(day)
        train = [(r, w) for r, w in zip(rows_, weights) if r.day < day and r.closed < start]
        t_rows, t_w = [r for r, _w in train], [w for _r, w in train]
        if len({r.day for r in t_rows}) < min_train or len({r.y for r in t_rows}) < 2:
            continue
        test = [(r, w) for r, w in zip(rows_, weights) if r.day == day]
        items = [r for r, _w in test]
        usual = sum(r.y * w for r, w in train) / sum(t_w)
        p = _fit(t_rows, t_w, lam, inputs=inputs, test_day=day)(items)
        s = _fit(t_rows, t_w, lam, inputs=SCORE_ONLY, test_day=day)(items)
        out.extend((r, float(pi), float(usual), float(si), w)
                   for (r, w), pi, si in zip(test, p, s))
    return out


def score(scored, *, n_boot=None) -> dict:
    """Raw figures for one population. A difference is the model's loss minus the
    baseline's per day: negative is the model better."""
    n_boot = cfg.bootstrap_draws() if n_boot is None else n_boot
    y = [r.y for r, *_ in scored]
    p, u, s, w = ([t[i] for t in scored] for i in (1, 2, 3, 4))
    days = [r.day for r, *_ in scored]

    def loss(q):
        return [(a - b) ** 2 for a, b in zip(q, y)]

    def diff(q):
        return (metrics.day_bootstrap_diff(loss(p), loss(q), days, w, n_boot=n_boot)
                if scored else None)

    return {"days": len(set(days)), "trades": len(scored),
            "brier": metrics.brier(p, y, w), "brier_usual": metrics.brier(u, y, w),
            "brier_score": metrics.brier(s, y, w), "diff_usual": diff(u),
            "diff_score": diff(s), "reliability": metrics.reliability(p, y, w),
            "last_day": max(days, default=None)}


def evaluate(signals_db=None, trades_db=None) -> list:
    """One entry per configured population that has labelled trades, with
    ``inputs`` (each trade's, for drift), ``trades_known`` and ``wins``."""
    by_type = signal_rows(signals_db)
    groups = [(k, by_type.get(k), SIGNAL_INPUTS) for k in cfg.entry_types()]
    if cfg.entry_ideas():
        groups.append((IDEAS, stored_idea_rows(trades_db), IDEA_INPUTS))
    out = []
    for kind, rows_, inputs in groups:
        if not rows_:
            continue
        out.append({"type": kind, **score(walk_forward(rows_, inputs)),
                    "trades_known": len(rows_), "wins": sum(r.y for r in rows_),
                    "inputs": [(r.day, {k: r.x.get(k) for k in inputs}) for r in rows_]})
    return out


__all__ = ["IDEAS", "IDEA_INPUTS", "Row", "SIGNAL_INPUTS", "evaluate", "idea_label",
           "idea_rows", "load_ideas", "score", "signal_rows", "stored_idea_rows",
           "walk_forward"]
