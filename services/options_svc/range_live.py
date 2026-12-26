"""The range forecast, made during the session (ML roadmap Phase 2, approach B).

``range_forecast`` scores the forecast each night on history. This module makes
the same forecast LIVE: after each Opening Scalp 15-minute slot has topped up
today's 5-minute bars (so it costs no request of its own), for each configured
symbol it

* takes today's bars that have CLOSED, in an unbroken run from the open;
* fits the three models (forecast, realised-volatility yardstick, implied
  move) on every earlier complete session, on the same 15-minute grid as now,
  through ``range_forecast``'s own row builder, inputs and fit;
* publishes ``cache:options:range_live`` (the private Expected Move page reads
  it) and keeps each forecast, write-once, in ``scalp.db`` ``range_live``.

``evaluate`` scores what was really said against what then happened, once the
day's session is complete; Model Health shows it beside the nightly score.

Shadow: no rule, score, alert or trade reads any of this. A half day makes no
forecast (the fits hold no early-close session). Imports nothing from
``compute``. ``run`` never raises.
Design: docs/plans/2026-12-26-range-forecast-live-design.md
"""
from __future__ import annotations

import datetime as _dt
import logging
import math
from collections import defaultdict

from services import _degrade
from shared import market_calendar as mc
from shared import model_health_config as cfg

from services.options_svc import range_forecast as rf
from services.options_svc import scalp_store

log = logging.getLogger("options_svc.range_live")

VIEW = "cache:options:range_live"
_AREA = "options.range_live"


def _ct(now):
    if now is None:
        return _dt.datetime.now(mc.CT)
    return now.replace(tzinfo=mc.CT) if now.tzinfo is None else now.astimezone(mc.CT)


def closed_bars(symbol, day, now_ts, db_path=None) -> list:
    """Today's 5-minute bars of the regular session that have closed by
    ``now_ts``, as an unbroken run from the open: the run ends at the first
    missing bar, and a bar still forming is never read."""
    open_ts = int(mc.regular_open_on(day).timestamp())
    out = []
    for i, bar in enumerate(scalp_store.bars(symbol, rf.BAR_MIN, open_ts, int(now_ts),
                                             db_path=db_path)):
        if bar.ts != open_ts + i * rf.BAR_SEC or bar.ts + rf.BAR_SEC > now_ts:
            break
        out.append(bar)
    return out


def _volume(bars, k) -> float:
    return float(sum(b.volume or 0.0 for b in bars[:k]))


def _symbol(symbol, vix, vol_symbol, day, now_ts, load, db_path):
    """One symbol's forecast entry, or ``None`` when it cannot be made (too few
    closed bars, stale bars, too little history)."""
    iso = day.isoformat()
    open_dt, close_dt = mc.regular_open_on(day), mc.regular_close_on(day)
    session_min = int((close_dt - open_dt).total_seconds() // 60)
    close_min = close_dt.hour * 60 + close_dt.minute
    open_min = close_min - session_min

    today = {s: closed_bars(s, day, now_ts, db_path) for s in {symbol, vix, vol_symbol}}
    k = min(len(b) for b in today.values())
    if k < rf.MIN_BARS or k >= session_min // rf.BAR_MIN:
        return None
    t = open_min + k * rf.BAR_MIN
    lag_min = (now_ts - open_dt.timestamp()) / 60.0 - k * rf.BAR_MIN
    if lag_min > cfg.range_live_max_lag_min():
        return None

    before = {s: {d: v for d, v in load(s).items() if d < iso}
              for s in (symbol, vix, vol_symbol)}
    sym_s, vix_s, vol_s = before[symbol], before[vix], before[vol_symbol]
    days = sorted(sym_s)
    prior_vol = sorted(vol_s)[-cfg.range_volume_sessions():]
    if len(days) < 5 or len(prior_vol) < 5:
        return None

    # The fits' rows sit on the same 15-minute grid as this forecast time.
    step, first = cfg.range_step_min(), cfg.range_first()
    horizons = cfg.range_horizons()
    train = rf.rows(sym_s, vix_s, vol_s, horizons, first=first + (t - first) % step)

    bars = today[symbol][:k]
    rv = [sum(r * r for r in rf.returns(sym_s[d].bars)) for d in days[-5:]]
    base = rf.base_inputs(
        k, rf.returns(bars), today[vix], _volume(today[vol_symbol], k),
        [_volume(vol_s[d].bars, k) for d in prior_vol], rv[-1], sum(rv) / 5.0,
        rf.overnight_gap(bars[0].open, sym_s[days[-1]].bars[-1].close),
        close_min - t, cfg.range_floor())
    price = bars[-1].close
    if not price > 0:
        return None

    out = []
    for h in horizons:
        span = close_min - t if h == 0 else h
        if span <= 0 or t + span > close_min:
            continue
        mine = [r for r in train if r.horizon == h]
        train_days = len({r.day for r in mine})
        if train_days < cfg.range_min_train_days():
            continue
        q = rf.fit_predict(mine, rf.horizon_inputs(base, span))
        if not all(math.isfinite(v) for qs in q.values() for v in qs):
            continue
        low, mid, high = (math.exp(v) * price for v in q["forecast"])
        out.append({"horizon": h, "minutes": span, "q": q, "train_days": train_days,
                    "low": low, "mid": mid, "high": high,
                    "implied_mid": math.exp(q["implied"][1]) * price,
                    "usual_mid": math.exp(q["yardstick"][1]) * price})
    if not out:
        return None
    return {"t_min": t, "price": price, "vol_index": vix, "horizons": out}


def build(now=None, db_path=None):
    """The view's payload at ``now`` (default: now, Central), or ``None`` when
    no symbol has a forecast: not a full trading day, no fresh closed bars, or
    too little history. ``low`` / ``mid`` / ``high`` are the forecast's 10th,
    50th and 90th percentile range in price points; ``q`` holds every model's
    percentiles of the log range over price, which is what is scored."""
    now = _ct(now)
    day = now.date()
    if not mc.is_trading_day(day) or mc.session_close_on(day) != mc.regular_close_on(day):
        return None
    cache = {}

    def load(sym):
        if sym not in cache:
            cache[sym] = rf.sessions(sym, db_path)
        return cache[sym]

    volume_from = cfg.range_volume_from()
    symbols = {}
    for symbol, vix in cfg.range_symbols().items():
        try:
            entry = _symbol(symbol, vix, volume_from.get(symbol, symbol), day,
                            now.timestamp(), load, db_path)
        except Exception:
            _degrade.degraded(_AREA, detail=f"symbol {symbol}")
            continue
        if entry:
            symbols[symbol] = entry
    if not symbols:
        return None
    return {"day": day.isoformat(), "made_at": now.isoformat(timespec="seconds"),
            "symbols": symbols, "statements": statements(symbols)}


#: A symbol's name in a sentence a market report prints (plain English: the
#: name first, the ticker only where two funds could be confused).
NAMES = {"$SPX": "The S&P 500 index", "SPY": "The S&P 500 fund (SPY)",
         "QQQ": "The Nasdaq 100 fund (QQQ)", "$NDX": "The Nasdaq 100 index",
         "IWM": "The Russell 2000 fund (IWM)"}
UNDER_TEST = ("The app's range forecast is still under test: no rule, score or trade "
              "uses it, and it says how far, never which way.")


def statements(symbols) -> list:
    """Finished sentences for the market reports, which print them word for
    word (as they do ``cache:market:volume``'s): the caveat, then one sentence
    per symbol for the longest horizon forecast, the rest of the session when
    it is there. Empty when no symbol has a horizon."""
    out = []
    for symbol, entry in symbols.items():
        hs = entry.get("horizons") or []
        if not hs:
            continue
        h = next((x for x in hs if x["horizon"] == 0), max(hs, key=lambda x: x["minutes"]))
        t = entry["t_min"]
        stretch = ("the rest of the session" if h["horizon"] == 0
                   else f"the next {h['minutes']} minutes")
        name = NAMES.get(symbol, symbol.replace("$", ""))
        out.append(
            f"{name} is likely to travel about {h['mid']:,.2f} points from high to low "
            f"over {stretch}, most probably between {h['low']:,.2f} and {h['high']:,.2f}, "
            f"where the volatility index implies about {h['implied_mid']:,.2f} "
            f"(forecast from the bars closed by {t // 60:02d}:{t % 60:02d} Central).")
    return [UNDER_TEST] + out if out else []


def _log_rows(payload) -> list:
    return [(payload["day"], entry["t_min"], symbol, h["horizon"], payload["made_at"],
             {"q": h["q"], "price": entry["price"], "minutes": h["minutes"]})
            for symbol, entry in payload["symbols"].items() for h in entry["horizons"]]


def run(bus, now=None, db_path=None):
    """Make, publish and keep the forecast. Returns the payload, or ``None``
    when it is switched off, there is nothing to say, or it failed (counted as
    ``options.range_live``). Never raises."""
    try:
        if not cfg.range_live_enabled():
            return None
        payload = build(now, db_path)
        if payload is None:
            return None
        bus.cache_set(VIEW, payload)
    except Exception:
        _degrade.degraded(_AREA, detail="run")
        return None
    try:
        scalp_store.save_range_live(_log_rows(payload), db_path=db_path)
    except Exception:
        _degrade.degraded(_AREA, detail="save")
    return payload


def evaluate(db_path=None) -> dict:
    """``{(symbol, horizon): range_forecast.summarise fields}`` over the stored
    live forecasts whose session is now complete: what was said at the time
    against the range that followed. A forecast of a day still running, or of a
    day with a missing bar, is left out."""
    floor = cfg.range_floor()
    sessions = {}
    pred = defaultdict(lambda: {m: [] for m in rf.MODELS})
    ys, days = defaultdict(list), defaultdict(list)
    for day, t_min, symbol, horizon, body in scalp_store.range_live_all(db_path):
        if symbol not in sessions:
            sessions[symbol] = rf.sessions(symbol, db_path)
        s = sessions[symbol].get(day)
        q = body.get("q") if isinstance(body, dict) else None
        if s is None or not isinstance(q, dict) or any(m not in q for m in rf.MODELS):
            continue
        session_min = len(s.bars) * rf.BAR_MIN
        k = (t_min - (s.close_min - session_min)) // rf.BAR_MIN
        if k < 1:
            continue
        y = rf.realised(s.bars, k, body.get("minutes") or 0, session_min, floor)
        if y is None:
            continue
        key = (symbol, horizon)
        for m in rf.MODELS:
            pred[key][m].append(q[m])
        ys[key].append(y)
        days[key].append(day)
    return {key: rf.summarise(pred[key], ys[key], days[key]) for key in ys}


__all__ = ["VIEW", "NAMES", "UNDER_TEST", "closed_bars", "build", "statements", "run",
           "evaluate"]
