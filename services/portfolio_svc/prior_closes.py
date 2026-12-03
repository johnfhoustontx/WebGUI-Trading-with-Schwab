"""Each option leg's prior close, remembered while today's session runs.

The Portfolio's option day P/L is rebuilt from the prior session's close
(``src/day_pl.py``), read off Schwab's quote ``closePrice``. That field is the
prior close before the open and through the session, but some time after the
close Schwab moves it to TODAY's close: at 21:39 CT on 2026-12-02 it equalled
the mark on every SOFI leg, so each leg held overnight read a day P/L of 0 and a
Change % of +0.00% for the rest of the evening.

So the closes read during the regular session are kept (in a small gitignored
file, so a restart after the close, such as a promote, does not lose them) and
used after the close. :func:`resolve` decides which closes a rebuild may use:

* before the day's open: the quote's, which is still the prior close;
* from the open to the close (``session_close_on``, a half day's early close
  included): the quote's, and they are remembered for the day;
* after the close: only the remembered ones. A leg with none is left out, so
  its figure stays Schwab's (the rebuild's rule for a missing close), and a leg
  bought only today needs no close at all.

Pure but for the one file; never raises.
"""
from __future__ import annotations

import datetime
import json
import threading

from repo_paths import PORTFOLIO_ANALYZER
from shared import market_calendar

_IO_LOCK = threading.Lock()


def memory_path():
    """Where the day's remembered closes are kept (gitignored)."""
    return PORTFOLIO_ANALYZER / "data" / "prior_closes.json"


def load(path=None) -> dict:
    """``{"day": ISO date, "closes": {symbol: close}}``; a missing or
    unreadable file is an empty memory."""
    try:
        raw = json.loads((path or memory_path()).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"day": None, "closes": {}}
    if not isinstance(raw, dict) or not isinstance(raw.get("closes"), dict):
        return {"day": None, "closes": {}}
    closes = {k: float(v) for k, v in raw["closes"].items()
              if isinstance(k, str) and isinstance(v, (int, float))
              and not isinstance(v, bool)}
    return {"day": raw.get("day"), "closes": closes}


def save(memory, path=None) -> None:
    path = path or memory_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(memory, indent=1, sort_keys=True), encoding="utf-8")
    tmp.replace(path)


def phase(day: str, now) -> str:
    """``"before"`` the day's open, ``"session"`` from the open to its close
    (the close instant inside), or ``"after"``. ``now`` is CT-aware."""
    d = datetime.date.fromisoformat(day)
    if now < market_calendar.regular_open_on(d):
        return "before"
    if now <= market_calendar.session_close_on(d):
        return "session"
    return "after"


def resolve(quoted, day: str, now, path=None) -> dict:
    """The prior closes ``day``'s day P/L is rebuilt with, given the quote's
    ``closePrice`` per symbol (``quoted``) read at ``now``. See the module
    docstring for the three phases."""
    quoted = dict(quoted or {})
    when = phase(day, now)
    if when == "before":
        return quoted
    with _IO_LOCK:
        memory = load(path)
        known = memory["closes"] if memory["day"] == day else {}
        if when == "after":
            return dict(known)
        merged = {**known, **quoted}
        if memory["day"] != day or merged != known:
            try:
                save({"day": day, "closes": merged}, path)
            except OSError:
                pass        # unremembered: after the close these legs stay Schwab's
    return quoted
