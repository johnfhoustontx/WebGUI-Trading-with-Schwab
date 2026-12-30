"""The price line on each Symbol page tile.

A tile draws two stretches of price: the LEFT one is the last finished regular
session, the RIGHT one is what the market is doing now:

* pre-market: yesterday's session, then this morning's pre-market;
* the session: yesterday's session, then today's;
* after the close (and overnight, and on a day with no session): the session
  that just ended, then its post-market.

Two sources fill it. Schwab's bars are fetched ONCE per symbol for each left
session (so once after a start, and once after each close), a few symbols at a
time and outside the minutes the options scan and the gamma poll own. After
that the Macro Board's own quote poll, which already carries every held symbol,
adds the newest price: following the line costs no request.

A price joins the line at the time it TRADED, never at the time it was read:
before the open a stock that has not traded still quotes last evening's price,
and drawing that as this morning's would invent a pre-market.

``cache:market:held_lines`` carries no timestamp, so a still tape bumps no
version. Design: docs/plans/2026-12-30-symbol-tile-price-line-design.md
"""
import datetime as dt
import threading
import time

from services import _degrade
from services.market_svc import classify, held_quotes
from shared import market_calendar as mc
from shared import symbol_snapshot_config as cfg
from shared.numeric import finite

CACHE = "cache:market:held_lines"
PRE, SESSION, POST = "pre", "session", "post"
# Two trading days of bars always hold the left session and the right stretch.
BAR_PERIOD_DAYS = 2


def layout(now) -> dict:
    """``{"phase", "left": (start, end), "right": (start, end)}`` at ``now``,
    aware Central datetimes (pure)."""
    now = now.astimezone(mc.CT)
    phase, day = mc.day_phase(now), now.date()
    pre_start, post_end, _night = mc.day_phase_bounds()

    def session(d):
        return mc.regular_open_on(d), mc.session_close_on(d)

    if phase is mc.DayPhase.PREMARKET:
        # Schwab's bars begin at ``premarket_from``; before it, the whole
        # pre-market so far.
        start = dt.time.fromisoformat(cfg.config()["line"]["premarket_from"])
        if pre_start < start <= now.time():
            pre_start = start
        return {"phase": PRE, "left": session(mc.prev_trading_day(day)),
                "right": (dt.datetime.combine(day, pre_start, tzinfo=mc.CT),
                          mc.regular_open_on(day))}
    if phase is mc.DayPhase.REGULAR:
        return {"phase": SESSION, "left": session(mc.prev_trading_day(day)),
                "right": session(day)}
    # Post-market, overnight or closed: the last session that has ended.
    if not mc.is_trading_day(day) or now <= mc.session_close_on(day):
        day = mc.prev_trading_day(day)
    return {"phase": POST, "left": session(day),
            "right": (mc.session_close_on(day),
                      dt.datetime.combine(day, post_end, tzinfo=mc.CT))}


def drawn(held) -> list:
    """The held symbols that get a line: not an index or a future, whose tiles
    are off by default and which have no pre-market of their own."""
    return [s for s in held if cfg.kind_by_name(s) is None]


def quiet(now) -> bool:
    """True in a minute the bars may be fetched: not while the options scan
    fetches its chains (:02-:05 of each quarter hour), nor in the first minute
    after the hour and half hour, when Schwab refuses calls."""
    return now.minute % 15 not in (2, 3, 4, 5) and now.minute % 30 != 0


def _bucket(ts, step):
    return int(ts // step) * step


def _line(bars, quote, where) -> dict | None:
    """One symbol's line, or ``None`` when nothing is known of it (pure)."""
    (l0, l1), (r0, r1) = [(a.timestamp(), b.timestamp())
                          for a, b in (where["left"], where["right"])]
    left = [p for t, p in sorted(bars.items()) if l0 <= t < l1]
    right = [[round((t - r0) / (r1 - r0), 4), p]
             for t, p in sorted(bars.items()) if r0 <= t < r1]
    last, change, post = quote or (None, None, None)
    # The left session's official close, off the quote; its last bar without one.
    off = post if where["phase"] == POST else change
    close = last - off if last is not None and off is not None else None
    if close is None or close <= 0:
        close = left[-1] if left else None
    if close is None:
        return None
    return {"close": round(close, 4), "left": left, "right": right}


class Lines:
    """The bars and the newest quote of every held symbol, in memory. The poll
    writes it from one thread and the bar fetch from another."""

    def __init__(self):
        self._lock = threading.Lock()
        self._bars, self._quotes = {}, {}
        self._seeded, self._failed = {}, {}

    def observe(self, raw, held, now, step) -> None:
        """Take the poll's quotes: each price joins the bar it traded in."""
        if not held:              # the matrix could not be read: forget nothing
            return
        where = layout(now)
        keep_from = where["left"][0].timestamp()
        end = where["right"][1].timestamp()
        with self._lock:
            wanted = set(drawn(held))
            for store in (self._bars, self._quotes, self._seeded, self._failed):
                for gone in set(store) - wanted:
                    del store[gone]
            for sym in wanted:
                bars = self._bars.setdefault(sym, {})
                for old in [t for t in bars if t < keep_from]:
                    del bars[old]
                got = classify.normalize_quote(raw.get(sym) or {})
                if got is None:
                    continue
                q = raw[sym].get("quote", raw[sym])
                self._quotes[sym] = (got[0], got[1], finite(q.get("postMarketChange")))
                if where["phase"] != SESSION and held_quotes.fell_back(raw[sym]):
                    continue               # the close again, not a trade
                traded = finite(q.get("tradeTime"))
                if traded is not None and keep_from <= traded / 1000 < end:
                    bars[_bucket(traded / 1000, step)] = round(got[0], 4)

    def owed(self, now, retry_sec) -> list:
        """The symbols whose bars are not fetched yet for this left session."""
        day, at = layout(now)["left"][0].date(), now.timestamp()
        with self._lock:
            return [s for s in self._bars if self._seeded.get(s) != day
                    and at - self._failed.get(s, float("-inf")) >= retry_sec]

    def seed(self, sym, candles, now, step) -> None:
        """Take one symbol's bars. ``None`` is a failed fetch: tried later."""
        with self._lock:
            if sym not in self._bars:
                return
            if candles is None:
                self._failed[sym] = now.timestamp()
                return
            for c in candles:
                at, price = finite(c.get("datetime")), finite(c.get("close"))
                if at is not None and price is not None and price > 0:
                    self._bars[sym][_bucket(at / 1000, step)] = round(price, 4)
            self._seeded[sym] = layout(now)["left"][0].date()

    def view(self, now) -> dict:
        where = layout(now)
        end = where["right"][1]
        with self._lock:
            lines = {s: _line(bars, self._quotes.get(s), where)
                     for s, bars in self._bars.items()}
        return {"phase": where["phase"], "ends": f"{end.hour}:{end:%M}",
                "lines": {s: v for s, v in lines.items() if v is not None}}


LINES = Lines()


def _now():
    return dt.datetime.now(mc.CT)


def observe(raw, held) -> None:
    LINES.observe(raw, held, _now(), cfg.config()["line"]["bar_min"] * 60)


def refresh(bus, state, now=None) -> None:
    """Fetch a few owed symbols' bars, then publish when it is time. Beside the
    poll, never inside it; ``state`` is the caller's dict. Never raises."""
    try:
        from services.market_svc import compute
        line, now = cfg.config()["line"], now or _now()
        step = line["bar_min"] * 60
        if quiet(now):
            for sym in LINES.owed(now, line["retry_min"] * 60)[:line["fetch_batch"]]:
                LINES.seed(sym, compute.fetch_bars(
                    sym, period_days=BAR_PERIOD_DAYS, frequency=line["bar_min"],
                    extended=True), now, step)
        due = state.get("at"), state.get("phase")
        phase, at = layout(now)["phase"], time.monotonic()
        if due[0] is not None and phase == due[1] and at - due[0] < line["publish_sec"]:
            return
        payload = LINES.view(now)
        if payload["lines"]:              # nothing known yet: keep the last view
            bus.cache_set(CACHE, payload, skip_unchanged=True)
            state.update(at=at, phase=phase)
    except Exception:  # noqa: BLE001 - a tile's line, never the board
        _degrade.degraded("market.held_lines")
