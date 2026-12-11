"""The index-futures tiles' prior close across the 17:00 CT reopen.

**The defect (measured on prod, 2026-12-10 17:50 CT).** At the reopen Schwab's
quote for an index future starts the NEW session — ``openPrice``, ``highPrice``
and ``lowPrice`` were already the evening's — but keeps the OLD reference:
/ESH27 carried ``closePrice`` 7330.25 (the 12-09 settle) and ``netChange``
-228.25, when the 12-10 session had closed at 7116.50. The tile read -3.04% for
an evening that was down 0.13%. /ESZ26 was stale in exactly the same way, so
it is not a contract-roll effect, and ``settleTime`` showed Schwab had the
settlement at 16:39 CT without applying it.

**Why not daily bars.** Schwab's ``/pricehistory`` ignores the contract month:
/ESH27 and /ESZ26 return identical daily and minute candles, the front
contract's. Measuring H27 against them reads +67 points, the wrong sign.

**The fix.** During the halt (16:00-17:00 CT, and the whole weekend from
Friday 16:00 to Sunday 17:00) nothing trades, so the quote's ``lastPrice`` is
the session's final trade. Each contract's is captured then, with the
``closePrice`` the quote carried at the START of that halt — the reference
that identifies a stale quote afterwards. After the reopen, while the quote
still carries that same reference, the day's change is measured from the
captured price. Once Schwab rolls its reference, its own numbers stand again.

The captured price is the session's last TRADE, not its settlement; the two
differ by a few ticks at most, which Schwab's own daily close does as well.

The halt times are the exchange's, not a tunable. Pure: no I/O here; the
caller owns the store (``compute.collect`` keeps it in Redis so a restart
after the reopen still has it).
"""
from datetime import date, datetime, time, timedelta

from shared.market_calendar import CT
from shared.numeric import parsed_finite as _num

HALT_START = time(16, 0)   # CME equity-index futures daily maintenance halt
REOPEN = time(17, 0)

_FRI, _SAT, _SUN = 4, 5, 6


def _ct(now: datetime) -> datetime:
    return now.astimezone(CT) if now.tzinfo else now.replace(tzinfo=CT)


def in_halt(now: datetime) -> bool:
    """True while the index futures are not trading: 16:00-17:00 CT on a
    weekday, and the weekend from Friday 16:00 to Sunday 17:00."""
    n = _ct(now)
    wd, t = n.weekday(), n.time()
    if wd == _SAT:
        return True
    if wd == _SUN:
        return t < REOPEN
    if wd == _FRI:
        return t >= HALT_START
    return HALT_START <= t < REOPEN


def last_ended_session(now: datetime) -> date:
    """The weekday whose 16:00 CT close is the most recent one at or before
    ``now`` — the session the current quote's reference should describe."""
    n = _ct(now)
    d = n.date()
    if n.weekday() < _SAT and n.time() >= HALT_START:
        return d
    d -= timedelta(days=1)
    while d.weekday() >= _SAT:
        d -= timedelta(days=1)
    return d


def capture(store: dict, sym: str, quote: dict, now: datetime) -> bool:
    """Record ``sym``'s final price for the session that has just ended, during
    the halt only. Keeps the FIRST reference seen in a halt and the latest last
    price. Returns True when ``store`` changed."""
    if not in_halt(now):
        return False
    last = _num(quote.get("lastPrice"))
    ref = _num(quote.get("closePrice"))
    if last is None or ref is None or last <= 0:
        return False
    session = last_ended_session(now).isoformat()
    cur = store.get(sym)
    if cur and cur.get("session") == session:
        if cur.get("last") == last:
            return False
        store[sym] = {**cur, "last": last}
        return True
    store[sym] = {"session": session, "last": last, "ref": ref}
    return True


def reference(entry, quote: dict, now: datetime):
    """The captured close to measure from, or None to leave Schwab's numbers.

    Only after the reopen, only for a capture of the session that just ended,
    and only while the quote still carries the reference seen in that halt."""
    if not entry or in_halt(now):
        return None
    if entry.get("session") != last_ended_session(now).isoformat():
        return None
    close = _num(quote.get("closePrice"))
    ref = _num(entry.get("ref"))
    last = _num(entry.get("last"))
    if close is None or ref is None or last is None or last <= 0:
        return None
    if abs(close - ref) > 1e-9:
        return None
    return last


def apply(raw: dict, syms, store: dict, now: datetime):
    """Capture (in the halt) and correct (after the reopen) the futures quotes
    in ``raw``. Returns ``(raw, missing)``: a copy of ``raw`` with corrected
    quotes, and the symbols that, after the reopen, had no capture of the
    session that just ended — their Schwab numbers stand, unverified.

    ``store`` is updated in place."""
    out = dict(raw)
    missing = []
    for sym in syms:
        item = raw.get(sym)
        if not isinstance(item, dict):
            continue
        q = item.get("quote", item)
        if not isinstance(q, dict):
            continue
        if in_halt(now):
            capture(store, sym, q, now)
            continue
        entry = store.get(sym)
        if not entry or entry.get("session") != last_ended_session(now).isoformat():
            missing.append(sym)
            continue
        prior = reference(entry, q, now)
        last = _num(q.get("lastPrice"))
        if prior is None or last is None:
            continue
        change = last - prior
        fixed = {**q, "closePrice": prior, "netChange": change,
                 "futurePercentChange": change / prior * 100.0}
        out[sym] = {**item, "quote": fixed} if "quote" in item else fixed
    return out, missing
