"""Flow Alerts by symbol: what the page says, worked out from the day's alerts.

Pure: no NiceGUI, no bus, no settings, and never ``flow``, which imports the
panel that stands on this. Everything here takes the list ALREADY filtered by
``flow._shown``; an alert the website may not show never reaches this module.

An alert says something large traded, not which way. No function here says who
started a trade.

Design: docs/plans/2026-12-24-flow-alerts-by-symbol-design.md
"""
import datetime as _dt
from dataclasses import dataclass
from zoneinfo import ZoneInfo

from pages import fmt as _fmt
from shared import market_calendar as _mc
from shared.numeric import finite

from . import net_prem_config as _cfg

_CT = ZoneInfo("America/Chicago")
SLOT_MIN = 30

MIN_ALERTS = _cfg.value("alerts_headline", "min_alerts")
TURN_POINTS = _cfg.value("alerts_headline", "turn_points")
LEAD_SHARE = _cfg.value("alerts_headline", "lead_share")

# Chip key -> the service's alert types, in chip order, which is also the order
# "Biggest alert" ranks them in: an outsized bet is measured in directional
# exposure and unusual volume in premium, so their dollars do not compare.
KINDS = {"outsized": ("big_delta",), "unusual": ("uoa",), "shift": ("crossover",),
         "hedging": ("gamma_flip", "hiro_surge", "hiro_flip")}
CHIP_LABEL = {"outsized": "Outsized bet", "unusual": "Unusual volume",
              "shift": "Premium shift", "hedging": "Hedging"}
# The one set of words for an alert type, on every screen and in the spoken
# alert. They name the EVENT, not the detector, and each is a NOUN PHRASE:
# ``voice.flow_phrase`` says f"{kind} alert". The hedging model's turn is a
# "reversal", never a "flip", which is the gamma flip's word.
TYPE_LABEL = {"big_delta": "Outsized bet", "uoa": "Unusual volume",
              "crossover": "Premium shift", "gamma_flip": "Hedging flip",
              "hiro_surge": "Hedging surge", "hiro_flip": "Hedging reversal"}
_KIND_OF = {t: kind for kind, types in KINDS.items() for t in types}
_RANK = {kind: i for i, kind in enumerate(KINDS)}
CONTRACT_KINDS = ("outsized", "unusual")

# (type, the service's side) -> (call / put / None, what traded). An alert whose
# pair is not here cannot be placed on the page and is skipped.
_SIDES = {
    ("big_delta", "call"): ("call", "call"), ("big_delta", "put"): ("put", "put"),
    ("uoa", "call"): ("call", "call"), ("uoa", "put"): ("put", "put"),
    ("crossover", "calls_over"): ("call", "Calls over puts"),
    ("crossover", "puts_over"): ("put", "Puts over calls"),
    ("gamma_flip", "to_positive"): (None, "Now damping"),
    ("gamma_flip", "to_negative"): (None, "Now amplifying"),
    ("hiro_surge", "dealers_buying"): (None, "Dealers buying"),
    ("hiro_surge", "dealers_selling"): (None, "Dealers selling"),
    ("hiro_flip", "to_buying"): (None, "Now buying"),
    ("hiro_flip", "to_selling"): (None, "Now selling"),
}

ORDERS = ("count", "latest", "name")
SORTS = ("time", "symbol", "kind", "what", "size", "odd", "bought")


#############################################
# ALERTS
#############################################

@dataclass(frozen=True)
class Alert:
    id: str
    ts: float | None        # None: no usable time on this day
    symbol: str
    type: str
    kind: str               # a KINDS key
    side: str | None        # "call", "put", or None for a hedging alert
    way: str                # the service's own side word
    raw: dict               # the payload's alert, read-only

    def num(self, key):
        return finite(self.raw.get(key))

    @property
    def amount(self):
        """What ranks this alert among its own kind, or None."""
        if self.type == "crossover":
            both = [v for v in (self.num("call_prem"), self.num("put_prem")) if v is not None]
            return max(both, default=None)
        key = {"big_delta": "delta_notional", "uoa": "premium",
               "hiro_surge": "impact", "hiro_flip": "cum"}.get(self.type)
        v = self.num(key) if key else None
        return None if v is None else abs(v)

    @property
    def odd(self):
        """How unusual it is among its own kind, as a number, or None."""
        if self.type == "crossover":
            return _lead_ratio(self)
        key = {"big_delta": "pct_of_gross", "uoa": "vol_oi", "hiro_surge": "mult"}.get(self.type)
        return self.num(key) if key else None


def _lead_ratio(a):
    call, put = a.num("call_prem"), a.num("put_prem")
    if call is None or put is None or min(call, put) <= 0:
        return None
    return max(call, put) / min(call, put)


def day_of(view):
    """The payload's own date, else today's Central date."""
    try:
        return _dt.date.fromisoformat(view["date"])
    except (KeyError, TypeError, ValueError):
        return _dt.datetime.now(_CT).date()


def _time_on(ts, day):
    v = finite(ts)
    if v is None:
        return None
    try:
        return v if day is None or _dt.datetime.fromtimestamp(v, _CT).date() == day else None
    except (OverflowError, OSError, ValueError):
        return None


def alerts_of(alerts, day=None):
    """The usable alerts, in the order given. One that cannot be placed costs
    itself only. A time from another day reads as no time."""
    out, seen = [], set()
    for i, a in enumerate(alerts if isinstance(alerts, list) else ()):
        if not isinstance(a, dict):
            continue
        symbol, kind, way = a.get("symbol"), a.get("type"), a.get("side")
        if not all(isinstance(v, str) and v for v in (symbol, kind, way)):
            continue
        if (kind, way) not in _SIDES:
            continue
        aid = a.get("id")
        if not isinstance(aid, str) or not aid or aid in seen:
            aid = f"{symbol}|{kind}|row{i}"
        seen.add(aid)
        out.append(Alert(aid, _time_on(a.get("ts"), day), symbol, kind, _KIND_OF[kind],
                         _SIDES[kind, way][0], way, a))
    return out


#############################################
# HALF HOURS
#############################################

@dataclass(frozen=True)
class Column:
    key: str
    label: str
    spoken: str
    start: float | None
    end: float | None


def columns_of(day):
    """"Pre-open", the session's half hours, then everything from the close on.
    A half day ends at its early close."""
    t, close = _mc.regular_open_on(day), _mc.session_close_on(day)
    out = [Column("pre", "Pre-open", "before the open", None, t.timestamp())]
    while t < close:
        end = min(t + _dt.timedelta(minutes=SLOT_MIN), close)
        a, b = _fmt.clock(t), _fmt.clock(end)
        out.append(Column(a.replace(":", ""), a, f"{a} to {b}", t.timestamp(), end.timestamp()))
        t = end
    shut = _fmt.clock(close)
    out.append(Column("close", f"{shut} on", f"from {shut} on", close.timestamp(), None))
    return out


def column_index(alert, columns):
    if alert.ts is None:
        return None
    return next(i for i, c in enumerate(columns) if c.end is None or alert.ts < c.end)


#############################################
# THE HEADLINE
#############################################

def _sides(alerts):
    calls = sum(a.side == "call" for a in alerts)
    return calls, len(alerts) - calls


def _split(alerts, columns):
    """``(column, calls before, n before, calls after, n after)`` of the widest
    change of side, or None. Whole numbers throughout, so 40 points is 40."""
    best = None
    timed = [a for a in alerts if a.ts is not None]
    for column in columns[2:]:          # 09:00, each half hour, the close
        before = [a for a in timed if a.ts < column.start]
        after = [a for a in timed if a.ts >= column.start]
        n1, n2 = len(before), len(after)
        if min(n1, n2) < MIN_ALERTS:
            continue
        c1, c2 = _sides(before)[0], _sides(after)[0]
        turned = (2 * c1 > n1 and 2 * c2 < n2) or (2 * c1 < n1 and 2 * c2 > n2)
        gap = abs(c1 * n2 - c2 * n1)
        if not turned or 100 * gap < TURN_POINTS * n1 * n2:
            continue
        # gap / (n1 n2) >= best's, cross-multiplied; >= so a tie goes later
        if best is None or gap * best[1] >= best[0] * n1 * n2:
            best = (gap, n1 * n2, (column, c1, n1, c2, n2))
    return best[2] if best else None


def _so_far(n):
    return f"{n} alert{'' if n == 1 else 's'} so far"


def headline(alerts, columns):
    """``(title, detail)``. Contract alerts only: a premium shift can come from a
    price move alone, and a hedging alert has no call or put."""
    told = [a for a in alerts if a.kind in CONTRACT_KINDS]
    n = len(told)
    if n < MIN_ALERTS:
        return (f"{_so_far(len(alerts))} today",
                f"{n} of them on a contract, too few to compare calls with puts.")
    turn = _split(told, columns)
    if turn:
        column, c1, n1, c2, n2 = turn
        first, then = ("calls", "puts") if 2 * c1 > n1 else ("puts", "calls")
        k1, k2 = (c1, n2 - c2) if first == "calls" else (n1 - c1, c2)
        at = _fmt.clock(_dt.datetime.fromtimestamp(column.start, _CT))
        return (f"{first.capitalize()} led the alerts until {at}, then {then}",
                f"Before {at}, {k1} of {n1} contract alerts were {first}. "
                f"Since then, {k2} of {n2} were {then}.")
    calls, puts = _sides(told)
    side, k = ("calls", calls) if calls >= puts else ("puts", puts)
    detail = f"{k} of {n} contract alerts are on {side}."
    if 100 * k >= LEAD_SHARE * n:
        return f"{side.capitalize()} lead the alerts", detail
    return "Calls and puts are about even", detail


#############################################
# FILTERS
#############################################

def keep(alerts, side, hidden):
    return [a for a in alerts
            if a.kind not in hidden and (side == "all" or a.side == side)]


def chip_counts(alerts, side):
    """Today's count per chip: follows the side filter, never the type filter."""
    shown = keep(alerts, side, frozenset())
    return {kind: sum(a.kind == kind for a in shown) for kind in KINDS}


def _saved_types(saved):
    if not isinstance(saved, (list, tuple, set, frozenset)):
        return frozenset()
    return frozenset(t for t in saved if isinstance(t, str) and t in _KIND_OF)


def hidden_kinds(saved):
    """The chips that are off: every one of their types is saved as hidden. A
    setting that hides only some of a chip's types hides none of them."""
    off = _saved_types(saved)
    return frozenset(kind for kind, types in KINDS.items() if off.issuperset(types))


def saved_after(saved, chip):
    """The setting after a click on ``chip``. Types are saved, not chips, and
    the HIDDEN ones, so a type nobody has seen yet arrives shown."""
    return sorted(t for kind in hidden_kinds(saved) ^ {chip} for t in KINDS[kind])


#############################################
# THE GRID
#############################################

@dataclass(frozen=True)
class Row:
    symbol: str
    cells: tuple            # per column: (calls, hedging, puts)
    n: int
    biggest: Alert
    last: float | None


def _counts(alerts, columns):
    cells = [[0, 0, 0] for _ in columns]
    for a in alerts:
        i = column_index(a, columns)
        if i is not None:
            cells[i][{"call": 0, None: 1, "put": 2}[a.side]] += 1
    return tuple(tuple(c) for c in cells)


def totals(alerts, columns):
    return _counts(alerts, columns)


def _newest(ts):
    return -ts if ts is not None else float("inf")


def biggest(alerts):
    """The best kind, then the larger amount, then the newer one."""
    return min(alerts, key=lambda a: (_RANK[a.kind], a.amount is None,
                                      -(a.amount or 0), _newest(a.ts)))


def _name(symbol):
    return symbol.lstrip("$/").upper()


def grid(alerts, columns, order):
    by = {}
    for a in alerts:
        by.setdefault(a.symbol, []).append(a)
    rows = [Row(s, _counts(got, columns), len(got), biggest(got),
                max((a.ts for a in got if a.ts is not None), default=None))
            for s, got in by.items()]
    keys = {"count": lambda r: (-r.n, _newest(r.last), _name(r.symbol)),
            "latest": lambda r: (_newest(r.last), _name(r.symbol)),
            "name": lambda r: _name(r.symbol)}
    return sorted(rows, key=keys[order])


def chosen(rows, picked, shown):
    """The reader's pick if it has a row, else the one on screen if it still has
    one, else the first: the side list never hops to a new leader."""
    names = [r.symbol for r in rows]
    return next((s for s in (picked, shown) if s in names), names[0] if names else None)


#############################################
# THE LIST
#############################################

def sorted_list(alerts, key, reverse, bought):
    """``bought`` maps an alert id to its bought share. A missing value is last
    whichever way the column runs. Size and How unusual sort inside each kind,
    because their units differ, and the kinds keep their order."""
    inside = {"size": lambda a: a.amount, "odd": lambda a: a.odd}
    value = {"time": lambda a: a.ts, "symbol": lambda a: _name(a.symbol),
             "kind": lambda a: TYPE_LABEL[a.type], "what": lambda a: words(a)["what"],
             "bought": lambda a: bought.get(a.id), **inside}[key]
    # One poll's alerts share a time; the last one appended is the newest.
    out = sorted(reversed(list(alerts)), key=lambda a: _newest(a.ts))
    known = [a for a in out if value(a) is not None]
    known.sort(key=value, reverse=reverse)
    out = known + [a for a in out if value(a) is None]
    if key in inside:
        out.sort(key=lambda a: _RANK[a.kind])
    return out


#############################################
# WORDS
#############################################

def money(v):
    """Two decimals with a B form, and a true minus: ``$9.32B``."""
    v = finite(v)
    if v is None:
        return ""
    a = abs(v)
    body = f"${a / 1e9:,.2f}B" if a >= 999_995_000 else _fmt.money_short(a)
    return f"−{body}" if v < 0 else body


def share(fraction):
    return f"{fraction * 100:.1f}%"


def clock(ts):
    return "" if ts is None else _fmt.clock(_dt.datetime.fromtimestamp(ts, _CT))


def _contract(raw, side, dated=True):
    strike = finite(raw.get("strike"))
    if strike is None:
        return side.capitalize()
    text = f"{strike:.2f}".rstrip("0").rstrip(".") + f" {side}"
    if not dated:
        return text
    try:
        return f"{text}, {_fmt.day(_dt.date.fromisoformat(raw.get('expiry')))}"
    except (TypeError, ValueError):
        return text


def words(alert):
    """``what`` traded, its ``size`` and the size's ``unit``, how ``odd`` it is,
    and a sentence to ``say``. A figure that is missing is left out."""
    a, out = alert, {"what": _SIDES[alert.type, alert.way][1],
                     "size": "", "unit": "", "odd": "", "say": ""}
    if a.kind in CONTRACT_KINDS:
        out["what"] = _contract(a.raw, a.side, dated=a.num("dte") != 0)
        volume = a.num("volume")
        traded = "" if volume is None else f"{volume:,.0f} contracts traded"
    if a.type == "big_delta":
        part = a.num("pct_of_gross")
        out["size"], out["unit"] = money(a.num("delta_notional")), "exposure"
        out["odd"] = "" if part is None else f"{share(part)} of {a.symbol} flow"
        rest = "" if part is None else (
            f"{share(part)} of all the directional exposure in {a.symbol}")
        out["say"] = ", ".join(p for p in (traded, rest) if p)
    elif a.type == "uoa":
        oi, times = a.num("oi"), a.num("vol_oi")
        out["size"], out["unit"] = money(a.num("premium")), "premium"
        out["odd"] = "" if times is None else f"{times:,.1f}× open interest"
        out["say"] = traded + (f" against {oi:,.0f} already open"
                               if traded and oi is not None else "")
    elif a.type == "crossover":
        ahead, behind = (("call_prem", "put_prem") if a.side == "call"
                         else ("put_prem", "call_prem"))
        big, small, ratio = a.num(ahead), a.num(behind), _lead_ratio(a)
        if big is not None and small is not None:
            out["size"] = f"{money(big)} vs {money(small)}"
        if ratio is not None:
            out["odd"] = (f"{ratio:,.1f}× the {'puts' if a.side == 'call' else 'calls'}"
                          if ratio >= 3 else f"{(ratio - 1) * 100:.0f}% ahead")
        out["say"] = (f"{a.side.capitalize()} premium overtook the other side. "
                      "A move in the stock alone can cause this")
    elif a.type == "gamma_flip":
        spot, flip = a.num("spot"), a.num("flip")
        if spot is not None:
            out["size"], out["unit"] = _fmt.price(spot), "spot"
        if flip is not None:
            out["odd"] = f"flip level {_fmt.price(flip)}"
        out["say"] = ("Spot crossed the flip level. Dealer hedging now "
                      + ("damps" if a.way == "to_positive" else "amplifies") + " moves")
    elif a.type == "hiro_surge":
        impact, times, window = a.num("impact"), a.num("mult"), a.num("window_min")
        if impact is not None:
            out["size"] = f"≈{money(abs(impact))}"
            out["unit"] = f"in {_fmt.plain(window)} min" if window else ""
        out["odd"] = "" if times is None else f"{times:,.1f}× normal"
        out["say"] = ("Modelled dealer hedging ran several times its normal size. "
                      "An estimate")
    else:
        cum = a.num("cum")
        if cum is not None:
            out["size"], out["unit"] = f"≈{' ' if cum < 0 else ''}{money(cum)}", "net today"
        out["odd"] = "changed sign"
        out["say"] = ("The day's modelled hedging total changed sign to "
                      + a.way.removeprefix("to_") + ". An estimate")
    if not out["size"]:
        out["unit"] = ""
    if out["say"]:
        out["say"] += "."
    return out


#############################################
# YESTERDAY
#############################################

_READING = {"opened": "Mostly opened", "closed": "Mostly closed", "mixed": "Mixed"}
WAITING = "Waiting for today's open interest"
NO_READING = "No reading"


def _whole(v):
    v = finite(v)
    return "" if v is None else f"{v:,.0f}"


def _followup_row(r):
    verdict, ratio = r.get("verdict"), finite(r.get("oi_ratio"))
    side = r.get("side")
    out = {"symbol": r["symbol"],
           "contract": _contract(r, side) if side in ("call", "put") else "",
           "volume": "", "oi": "", "change": "",
           "reading": WAITING if verdict is None else NO_READING}
    if verdict in _READING:
        before, after = _whole(r.get("oi_prev")), _whole(r.get("oi_next"))
        sign = "−" if ratio is not None and ratio < 0 else "+"
        out |= {"volume": _whole(r.get("volume")), "reading": _READING[verdict],
                "oi": f"{before} → {after}" if before and after else "",
                "change": "" if ratio is None else f"{sign}{share(abs(ratio))}"}
    return out


def _joined(parts):
    return parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])}, and {parts[-1]}"


def followup(rows, date=None):
    """Yesterday's flagged contracts after a night: ``{"sentence", "rows"}``, or
    None when nothing is published. An expired contract is counted, not listed."""
    rows = [r for r in (rows if isinstance(rows, list) else ())
            if isinstance(r, dict) and isinstance(r.get("symbol"), str)]
    if not rows:
        return None

    def count(*verdicts):
        return sum(r.get("verdict") in verdicts for r in rows)

    n, gone, waiting = len(rows), count("expired"), count(None)
    left = n - gone
    read = count(*_READING)
    unread = left - read - waiting
    try:
        when = f" on {_fmt.day(_dt.date.fromisoformat(date), weekday=True)}"
    except (TypeError, ValueError):
        when = ""
    many = "" if n == 1 else "s"
    said = [f"Of {n:,} contract{many} flagged{when}, {gone:,} expired that day and cannot be read."
            if gone else f"{n:,} contract{many} {'was' if n == 1 else 'were'} flagged{when}."]
    if read:
        parts = [f"{count('closed') or 'none'} mostly closed old positions",
                 f"{count('mixed') or 'none'} {'was' if count('mixed') == 1 else 'were'} mixed",
                 f"{count('opened') or 'none'} mostly opened new ones"]
        if waiting:
            parts.append(f"{waiting} {'is' if waiting == 1 else 'are'} waiting "
                         "for today's open interest")
        if unread:
            parts.append(f"{unread} {'has' if unread == 1 else 'have'} no reading")
        said.append(f"Of {f'the other {left:,}' if gone else 'them'}, {_joined(parts)}.")
    else:
        for k, text in ((waiting, "waiting for today's open interest"),
                        (unread, "without a reading")):
            if k:
                who = f"The other {k:,}" if gone and k == left else f"{k:,}"
                said.append(f"{who} {'is' if k == 1 else 'are'} {text}.")

    def place(r):
        ratio = finite(r.get("oi_ratio")) if r.get("verdict") in _READING else None
        return r.get("verdict") is None, ratio is None, ratio or 0
    listed = sorted((r for r in rows if r.get("verdict") != "expired"), key=place)
    return {"sentence": " ".join(said), "rows": [_followup_row(r) for r in listed]}


#############################################
# THE REPLAY
#############################################

def frames(alerts, columns, order, rest=None):
    """What a replay shows, as steps: ``alerts`` one per alert in time order as
    ``[minute of the day, row, column, side, kind]``, side ``c`` / ``h`` / ``p``;
    ``t`` the distinct minutes; ``heads`` and ``big`` list only the steps where
    they change, as ``[step, title, detail]`` and ``[step, row, alert id]``.

    Rows are in the day's final order. An alert with no time joins at the end.
    The last head is ``rest``, the resting headline."""
    rows = {r.symbol: i for i, r in enumerate(grid(alerts, columns, order))}
    timed = sorted((a for a in alerts if a.ts is not None), key=lambda a: a.ts)
    out = {"t": [], "alerts": [], "heads": [], "big": []}
    if not timed:
        return out
    best = {}
    for i, a in enumerate(timed + [a for a in alerts if a.ts is None]):
        if a.ts is None:
            minute = out["t"][-1]
        else:
            at = _dt.datetime.fromtimestamp(a.ts, _CT)
            minute = at.hour * 60 + at.minute
        r = rows[a.symbol]
        out["alerts"].append([minute, r, column_index(a, columns),
                              {"call": "c", "put": "p"}.get(a.side, "h"), a.kind])
        top = biggest([*best.get(r, ()), a])
        if best.get(r) != (top,):
            best[r] = (top,)
            out["big"].append([i, r, top.id])
        what = words(a)["what"]
        head = [i, f"{minute // 60:02d}:{minute % 60:02d} CT, {_so_far(i + 1)}",
                f"Latest: {a.symbol} {what[0].lower()}{what[1:]}, {TYPE_LABEL[a.type].lower()}"]
        if out["t"] and out["t"][-1] == minute:     # one head a minute, its last
            out["heads"][-1] = head
        else:
            out["t"].append(minute)
            out["heads"].append(head)
    out["heads"][-1] = [len(out["alerts"]) - 1, *(rest or headline(alerts, columns))]
    return out
