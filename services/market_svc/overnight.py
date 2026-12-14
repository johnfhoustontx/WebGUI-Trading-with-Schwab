"""The overnight reading: ``cache:market:overnight``, 20:00 to the open.

Three readings, shown beside the closing trend and regime and fed to nothing:

* **Move** - ``/ES`` against its own price at the close, with SPY and QQQ.
* **Range** - Quiet, Usual or Wide against the nights before, read to the same hour.
  Measured to say something about the day's range (``tools/overnight_study.py``).
* **Path** - Rising, Falling or Sideways. Measured to say NOTHING about the day.

**Why these inputs.** Overnight the cash indices, breadth, SPY's own bars and (until
about 02:10) ``$VIX`` do not move; ``/ES`` 5-minute bars run all night. A stock's
``lastPrice`` stays at the evening's last trade until about 02:30 while its
``extended`` block is live, and from 03:00 it is the other way round. So the newer
of the two trades is the price, whatever the hour.

**The contract roll.** Schwab's ``/ES`` bars ignore the contract month and change to
the next contract into the Monday of expiry week: on 2026-12-13 they stepped 7082.75
to 7163.50. That night has no ``/ES`` move. Its range and path are sound: every night's
run from the 17:00 reopen, on one contract.

Design: docs/plans/2026-12-13-overnight-read-design.md.
"""
import datetime as _dt

from services import _degrade
from services.market_svc import compute, futures_ref
from shared import futures
from shared import market_calendar as mc
from shared import overnight_config as oc
from shared.contracts.market import MarketOvernight
from shared.numeric import finite, positive_finite

CACHE = "cache:market:overnight"
FUTURE = "/ES"
BAR_MIN = 5
_BAR = _dt.timedelta(minutes=BAR_MIN)
# The longest hole that may stand where a bar is wanted: at the close (an older
# price is not the close), at the reopen, and before the hour a night is read to.
_GAP = _dt.timedelta(minutes=30)
# How often in one night the history is asked for while it comes back short.
HISTORY_TRIES = 4


# ── which night ──────────────────────────────────────────────────────────────
def session_ahead(now):
    """The session the night at ``now`` leads into, or None outside 20:00 to the open."""
    at = now.astimezone(mc.CT)
    if mc.day_phase(at) not in (mc.DayPhase.OVERNIGHT, mc.DayPhase.PREMARKET):
        return None
    return at.date() if mc.is_trading_day(at.date()) and at < mc.regular_open_on(at.date()) \
        else mc.next_trading_day(at.date())


def night_start(session):
    """The close the night is measured from: the previous session's own."""
    return mc.session_close_on(mc.prev_trading_day(session))


def rolled(session, cfg) -> bool:
    """Whether the ``/ES`` bars change contract between the previous session and this one."""
    days = cfg["futures"]["bars_roll_days"]
    return (futures.front_month(FUTURE, session, days)
            != futures.front_month(FUTURE, mc.prev_trading_day(session), days))


# ── one night ────────────────────────────────────────────────────────────────
def _usable(bars):
    """``(start, open, high, low, close)`` per bar, in order; a bar with any
    unusable price is dropped."""
    out = []
    for b in bars or ():
        if not isinstance(b, dict):
            continue
        ms = finite(b.get("datetime"))
        px = [positive_finite(b.get(k)) for k in ("open", "high", "low", "close")]
        if ms is not None and None not in px:
            out.append((_dt.datetime.fromtimestamp(ms / 1000, mc.CT), *px))
    return sorted(out)


def reopen(session):
    """17:00 on the evening before ``session``: where every night's range and path
    start, so that all nights are the same length. Started at the previous close, a
    night after a weekday holiday also held the holiday's own futures trading and
    read Wide for being longer."""
    return _dt.datetime.combine(session - _dt.timedelta(days=1), futures_ref.REOPEN, mc.CT)


def night(bars, session, cutoff, cfg):
    """The night into ``session`` as read at ``cutoff``, or None when its first hours
    are missing. Only bars complete by ``cutoff`` count.

    ``move_pct`` is from the previous close, and None with no price there or on a
    roll night; ``range_pct`` and ``change_pct`` are from the 17:00 reopen. ``end``
    is the last bar's end, and ``whole`` whether that is close to ``cutoff``."""
    rows = [r for r in _usable(bars) if r[0] + _BAR <= cutoff]
    start, close_at = reopen(session), night_start(session)
    seg = [r for r in rows if r[0] >= start]
    if not seg or seg[0][0] - start > _GAP:
        return None
    last, base, roll = seg[-1][4], seg[0][1], rolled(session, cfg)
    before = [] if roll else [r for r in rows if close_at - _GAP <= r[0] + _BAR <= close_at]
    end = seg[-1][0] + _BAR
    return {"rolled": roll, "end": end, "whole": cutoff - end <= _GAP,
            "move_pct": (last / before[-1][4] - 1) * 100 if before else None,
            "change_pct": (last / base - 1) * 100,
            "range_pct": (max(r[2] for r in seg) - min(r[3] for r in seg)) / base * 100}


def path_word(change_pct, range_pct, cfg) -> str:
    p = cfg["path"]
    if abs(change_pct) < max(p["min_move_pct"], p["share"] * range_pct) or not change_pct:
        return "Sideways"
    return "Rising" if change_pct > 0 else "Falling"


def past_ranges(bars, session, cutoff, cfg) -> list:
    """The ranges of the nights before ``session``, newest first, each read to the
    same hour as ``cutoff``. A night with a hole at either end is skipped, not
    counted: it would pass for a quiet one."""
    cutoff = cutoff.astimezone(mc.CT)
    back = session - cutoff.date()
    rows = sorted((b for b in bars or () if isinstance(b, dict)
                   and finite(b.get("datetime")) is not None), key=lambda b: b["datetime"])
    out, s, want = [], session, cfg["range"]["nights"]
    for _ in range(sessions_back(cfg)):
        if len(out) == want:
            break
        s = mc.prev_trading_day(s)
        at = _dt.datetime.combine(s - back, cutoff.time(), mc.CT)
        lo, hi = reopen(s).timestamp() * 1000, at.timestamp() * 1000
        got = night([b for b in rows if lo <= b["datetime"] <= hi], s, at, cfg)
        if got is not None and got["whole"]:
            out.append(got["range_pct"])
    return out


def sessions_back(cfg) -> int:
    """Sessions of history to hold: the nights asked for, and a few to spare for
    nights with a hole in the bars."""
    return cfg["range"]["nights"] + 5


def range_word(range_pct, past, cfg):
    r = cfg["range"]
    if len(past) < r["min_nights"]:
        return None
    share = sum(p < range_pct for p in past) / len(past)
    return "Quiet" if share < r["quiet_below"] else "Wide" if share > r["wide_above"] else "Usual"


# ── stocks ───────────────────────────────────────────────────────────────────
def stock_move(symbol, quote, close, since):
    """``{symbol, pct, at}`` from the newer of the quote's two last trades, or None
    when the stock has not traded since the close."""
    close = positive_finite(close)
    trades = []
    for name in ("quote", "extended"):
        block = quote.get(name) if isinstance(quote, dict) else None
        if isinstance(block, dict):
            price, at = positive_finite(block.get("lastPrice")), finite(block.get("tradeTime"))
            if price is not None and at is not None and at / 1000 >= since.timestamp():
                trades.append((at / 1000, price))
    if close is None or not trades:
        return None
    at, price = max(trades)
    return {"symbol": symbol, "pct": (price / close - 1) * 100, "at": int(at)}


# ── fetch and publish ────────────────────────────────────────────────────────
def _history(state, session, start, cfg):
    """The bars of the nights before, fetched once a night. While the answer comes
    back short (``history_short``) it is used and asked for again, a few times."""
    key = (session, sessions_back(cfg))
    if state.get("history_for") != key:
        state.update(history=[], history_for=key, history_short=True, history_tries=0)
    if state["history_short"] and state["history_tries"] < HISTORY_TRIES:
        state["history_tries"] += 1
        first = session
        for _ in range(sessions_back(cfg)):
            first = mc.prev_trading_day(first)
        bars = compute.fetch_window(FUTURE, night_start(first), start)
        if bars and len(bars) >= len(state["history"]):
            state["history"] = bars
    return state["history"]


def _stocks(state, session, start, now, cfg) -> list:
    """Each stock's move. Its closing price is the last bar of the session, read
    once a night: the quote's ``closePrice`` changes meaning during the evening."""
    closes = state.setdefault("closes", {})
    if state.get("closes_for") != session:
        closes.clear()
        state["closes_for"] = session
    out = []
    for sym in cfg["stocks"]:
        if sym not in closes:
            rows = _usable(compute.fetch_window(sym, start - _GAP, start))
            rows = [r for r in rows if r[0] + _BAR <= start]
            if not rows:
                continue
            closes[sym] = rows[-1][4]
        got = stock_move(sym, compute.fetch_full_quote(sym), closes[sym], start)
        # A fund nobody trades at night still quotes its evening price.
        if got and now.timestamp() - got["at"] <= cfg["stock_max_age_min"] * 60:
            out.append(got)
    return out


def _publish(bus, state, payload) -> None:
    # No skip_unchanged: the payload carries its own ``as_of``.
    bus.cache_set(CACHE, MarketOvernight(**payload).model_dump())
    state["active"] = payload["active"]


def _take_down(bus, state) -> bool:
    """Replace a reading that is up with an inactive one, once."""
    if "active" not in state:
        env = bus.cache_get(CACHE)
        state["active"] = bool(env and isinstance(env.payload, dict) and env.payload.get("active"))
    if not state["active"]:
        return False
    _publish(bus, state, {"active": False})
    return True


def refresh(bus, state, now=None) -> bool:
    """Publish the reading when one is due; True when the view was written. Never raises.

    ``state`` is the caller's dict and survives between calls. A refresh that gets
    no futures bars publishes nothing: the last reading stays, and the pages grey
    it by age. At the open, and when switched off, the reading is taken down."""
    now = (now or _dt.datetime.now(mc.CT)).astimezone(mc.CT)
    try:
        cfg = oc.load()
        session = session_ahead(now) if cfg["enabled"] else None
        if session is None:
            state.pop("next_at", None)
            return _take_down(bus, state)
        step = cfg["refresh_min"] * 60
        settle = min(cfg["settle_sec"], step - 1)
        if "next_at" not in state:                # the night's first, or a restart's
            state["next_at"] = now.timestamp() // step * step + settle
        if now.timestamp() < state["next_at"]:
            return False
        start = night_start(session)
        bars = compute.fetch_window(FUTURE, start - _GAP, now)
        cutoff = _dt.datetime.fromtimestamp(
            now.timestamp() // (BAR_MIN * 60) * (BAR_MIN * 60), mc.CT)
        got = night(bars, session, cutoff, cfg)
        if got is None:
            state["next_at"] = now.timestamp() + cfg["retry_sec"]
            return False
        past = past_ranges(_history(state, session, start, cfg), session, cutoff, cfg)
        state["history_short"] = len(past) < cfg["range"]["nights"]
        as_of = int(got["end"].timestamp())
        moves = ([] if got["move_pct"] is None else
                 [{"symbol": FUTURE, "pct": got["move_pct"], "at": as_of}])
        _publish(bus, state, {
            "active": True, "session": session.isoformat(),
            "as_of": as_of, "since": int(start.timestamp()),
            "until": int(mc.regular_open_on(session).timestamp()),
            # Never less than two refreshes: a reading must outlive the wait for the next.
            "stale_after_sec": max(cfg["stale_after_min"] * 60, 2 * step),
            "rolled": got["rolled"], "moves": moves + _stocks(state, session, start, now, cfg),
            "range_pct": got["range_pct"], "range_word": (range_word(got["range_pct"], past, cfg) if got["whole"] else None),
            "nights": len(past),
            "path": path_word(got["change_pct"], got["range_pct"], cfg)})
        state["next_at"] = (now.timestamp() // step + 1) * step + settle
        return True
    except Exception:
        _degrade.degraded("market.overnight")
        state["next_at"] = now.timestamp() + oc.DEFAULTS["retry_sec"]
        return False
