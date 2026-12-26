"""The chances the app states, against what they claim, and whether a correction
learned on earlier trades would have been closer.

Each population's outcome is the event its chance is ABOUT:

* the Opening Scalp's chances: the study's own outcome (rows from ``model_health``);
* a captured credit signal's ``1 - |short delta|``: the short strike finished out
  of the money on the expiration date's close;
* a posted trade idea's probability of profit (read from its archived caption, the
  only place it is kept): the trade was worth more than it cost at that close.

The last two ignore how the trade was really closed, which the first Model Health
table scores. The correction is a line on the log-odds, held towards "change
nothing" (``[stated] penalty``), fitted before each day on trades settled before it.

⚠ Only SCORES leave this module. No corrected chance is published or shown: the
operator's rule for Model Health is "just flag it on the page, don't change anything".

Imports nothing from ``model_health`` or ``compute``.
Design: docs/plans/2026-12-26-stated-chance-correction-design.md
"""
from __future__ import annotations

import datetime as _dt
import json
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import numpy as np

import repo_paths
from repo_paths import OPTIONS_SCANNER
from shared import market_calendar as mc
from shared import model_health_config as cfg
from shared import structures
from shared.calibration import priced_win_rate
from shared.ml import logistic, metrics
from shared.numeric import parsed_finite

from services.options_svc import exit_chance, scalp_store, trade_idea
from services.options_svc.entry_chance import IDEAS, _read

#: Signal types in page order.
SIGNAL_TYPES = ("SWING", "0DTE", "INCOME")
#: The store of daily closes holds no index; these come from the 5-minute bars.
INDEX_SYMBOLS = ("$SPX",)
#: The smallest and largest chance whose log-odds are read, so a stated 100%
#: stays finite (a numerical convention, not a tunable).
_EDGE = 0.005
_POP = re.compile(r"\bPOP (\d+)%")
_PUTS, _CALLS = ("PCS", "CSP"), ("CCS", "CC")


@dataclass(frozen=True)
class Row:
    day: str        # the session the chance was stated
    settled: str    # the session its outcome was known
    p: float
    y: int


# ── prices ──────────────────────────────────────────────────────────────────
def closes(iv_db=None, scalp_db=None) -> dict:
    """``{(symbol, iso day): close}`` from the stored daily closes, with the
    index from the last regular-session 5-minute bar."""
    out = {(r["symbol"], r["bar_date"]): r["close"] for r in _read(
        iv_db or repo_paths.IV_HISTORY_DB,
        "SELECT symbol, bar_date, close FROM rv_history WHERE close > 0")}
    for symbol in INDEX_SYMBOLS:
        by_day = {}
        for bar in scalp_store.bars(symbol, 5, 0, 2 ** 40, db_path=scalp_db):
            by_day.setdefault(_dt.datetime.fromtimestamp(bar.ts, mc.CT).date(), []).append(bar)
        for day, bars in by_day.items():
            if not mc.is_trading_day(day):
                continue
            end = mc.session_close_on(day).timestamp()
            last = [b for b in bars if b.ts < end]
            # A day whose final bar is missing has no close here.
            if last and last[-1].ts == end - 300:
                out[(symbol, day.isoformat())] = last[-1].close
    return out


# ── captured signals ────────────────────────────────────────────────────────
def finished_out(strategy, short_strike, price):
    """1 when the short strike finished out of the money, 0 when in, None for a
    structure whose single short delta does not state that chance."""
    if strategy in _PUTS:
        return 1 if price >= short_strike else 0
    if strategy in _CALLS:
        return 1 if price <= short_strike else 0
    return None


def signal_rows(signals_db, prices) -> dict:
    """``{scanner type: [Row]}`` for the credit signals whose expiration has a close."""
    out = {}
    for r in _read(signals_db or OPTIONS_SCANNER / "data" / "signals.db",
                   "SELECT scanner_type, symbol, strategy, short_strike, expiration, "
                   "entry_short_delta, first_seen_date FROM signals "
                   f"WHERE {structures.not_tracked_sql()} ORDER BY first_seen_date"):
        p = priced_win_rate(r["entry_short_delta"], r["strategy"])
        strike = parsed_finite(r["short_strike"])
        price = prices.get((r["symbol"], r["expiration"]))
        if p is None or strike is None or price is None or not r["first_seen_date"]:
            continue
        y = finished_out(r["strategy"], strike, price)
        if y is not None:
            out.setdefault(r["scanner_type"], []).append(
                Row(r["first_seen_date"], r["expiration"], p, y))
    return out


# ── the trade ideas ─────────────────────────────────────────────────────────
def _stated(root, symbol, entered):
    """The probability of profit on the posted idea's archived caption, or None."""
    path = (Path(root) / f"{entered:%Y-%m-%d}"
            / trade_idea.filename({"symbol": symbol}, entered)).with_suffix(".txt")
    try:
        found = _POP.search(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):
        return None
    return int(found.group(1)) / 100.0 if found else None


def _legs(raw):
    """The legs of a one-expiration option trade, or None."""
    try:
        legs = json.loads(raw or "")
        ok = legs and len({lg["expiration"] for lg in legs}) == 1 and all(
            lg["kind"] in ("call", "put") and parsed_finite(lg["strike"]) is not None
            and lg["qty"] for lg in legs)
    except (TypeError, ValueError, KeyError):
        return None
    return legs if ok else None


def idea_rows(trades, ideas_dir, prices) -> list:
    """One ``Row`` per POSTED idea with a stated chance and a close on expiration."""
    out = []
    for r in trades:
        entered = exit_chance._when(r.get("entry_time"))
        legs, cost = _legs(r.get("legs")), parsed_finite(r.get("entry_credit"))
        price = prices.get((r.get("symbol"), r.get("expiration")))
        if r.get("source") != "trade_idea" or None in (entered, legs, cost, price):
            continue
        entered = entered.astimezone(mc.CT)
        p = _stated(ideas_dir, r["symbol"], entered)
        if p is None:
            continue
        pnl = trade_idea.payoff(legs, cost * trade_idea.MULT, price)
        out.append(Row(entered.date().isoformat(), r["expiration"], p, 1 if pnl > 0 else 0))
    return out


def stored_idea_rows(trades_db, prices) -> list:
    """Every posted idea, open or closed: only its expiration decides it."""
    return idea_rows(_read(
        trades_db or OPTIONS_SCANNER / "data" / "trades.db",
        "SELECT symbol, expiration, entry_time, entry_credit, legs, source FROM trades "
        "WHERE source = 'trade_idea' ORDER BY entry_time"), repo_paths.TRADE_IDEAS_DIR, prices)


# ── the correction and its score ────────────────────────────────────────────
def _design(rows_):
    p = np.clip([r.p for r in rows_], _EDGE, 1.0 - _EDGE)
    return np.column_stack([np.ones(len(rows_)), np.log(p / (1.0 - p))])


def _weights(rows_):
    count = Counter(r.day for r in rows_)
    return np.array([1.0 / count[r.day] for r in rows_])


def walk_forward(rows_, *, min_train_days=None, penalty=None) -> list:
    """``(row, corrected, usual rate, weight)`` per scored row, each day fitted on
    rows SETTLED before it."""
    min_train = cfg.stated_min_train_days() if min_train_days is None else min_train_days
    lam = cfg.stated_penalty() if penalty is None else penalty
    weights = _weights(rows_)
    out = []
    for day in sorted({r.day for r in rows_}):
        train = [i for i, r in enumerate(rows_) if r.day < day and r.settled < day]
        t = [rows_[i] for i in train]
        if len({r.day for r in t}) < min_train:
            continue
        # Weighed among the settled rows only: one still open must not thin its day.
        w, y = _weights(t), np.array([r.y for r in t], dtype=float)
        theta = logistic.map_fit(_design(t), y, w, np.array([0.0, 1.0]), np.full(2, lam))
        test = [i for i, r in enumerate(rows_) if r.day == day]
        p = logistic.sigmoid(_design([rows_[i] for i in test]) @ theta)
        usual = float((w * y).sum() / w.sum())
        out.extend((rows_[i], float(pi), usual, float(weights[i])) for i, pi in zip(test, p))
    return out


def score(scored, *, n_boot=None) -> dict:
    """Raw figures. Each difference is the correction's loss minus the other's:
    negative is the correction closer."""
    n_boot = cfg.bootstrap_draws() if n_boot is None else n_boot
    y, days = [r.y for r, *_ in scored], [r.day for r, *_ in scored]
    said = [r.p for r, *_ in scored]
    p, usual, w = ([t[i] for t in scored] for i in (1, 2, 3))

    def loss(q):
        return [(a - b) ** 2 for a, b in zip(q, y)]

    def diff(q):
        return (metrics.day_bootstrap_diff(loss(p), loss(q), days, w, n_boot=n_boot)
                if scored else None)

    return {"days": len(set(days)), "trades": len(scored),
            "brier": metrics.brier(p, y, w), "brier_stated": metrics.brier(said, y, w),
            "brier_usual": metrics.brier(usual, y, w), "diff_stated": diff(said),
            "diff_usual": diff(usual), "last_day": max(days, default=None)}


def gap(rows_) -> dict:
    """What was said and what happened on average, each day counting once."""
    w = _weights(rows_)
    total = float(w.sum())

    def mean(vals):
        return float((w * np.array(vals, dtype=float)).sum() / total) if total else None

    return {"said": mean([r.p for r in rows_]), "happened": mean([r.y for r in rows_])}


def evaluate(scalp, signals_db=None, trades_db=None, iv_db=None, scalp_db=None) -> list:
    """One entry per population with an outcome: ``scalp`` (``{key: [Row]}``, from
    ``model_health``) first, then the signals, then the ideas."""
    prices = closes(iv_db=iv_db, scalp_db=scalp_db)
    by_type = signal_rows(signals_db, prices)
    groups = [*scalp.items(), *((k, by_type.get(k)) for k in SIGNAL_TYPES),
              (IDEAS, stored_idea_rows(trades_db, prices))]
    return [{"type": kind, **score(walk_forward(rows_)), **gap(rows_),
             "trades_known": len(rows_), "days_known": len({r.day for r in rows_})}
            for kind, rows_ in groups if rows_]


__all__ = ["Row", "closes", "evaluate", "finished_out", "gap", "idea_rows", "score",
           "signal_rows", "stored_idea_rows", "walk_forward"]
