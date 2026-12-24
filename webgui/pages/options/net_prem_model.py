"""The Net Premium model: what the board, the headline, the spotlight and the
replay are drawn from.

Pure: no NiceGUI, no bus, no settings, and nothing from ``gamma`` (which imports
this). ``points`` is always ``{symbol: [(ts, call_dollars, put_dollars), ...]}``,
time ascending. Everything else here is in MILLIONS of dollars, or percent.

Net premium is the day's option volume valued at the CURRENT option price, calls
minus puts. It falls when prices fall and it is not money that changed hands, so
no sentence built here says traded, bought or sold.

Design: docs/plans/2026-12-24-net-premium-flow-redesign-design.md
"""
import datetime as _dt
import math
from bisect import bisect_right
from zoneinfo import ZoneInfo

from pages import fmt as _fmt
from shared import market_calendar as _mc
from shared.numeric import finite

from . import net_prem_config as _cfg

_CT = ZoneInfo("America/Chicago")

MAX_PLOTTED = _cfg.value("board", "max_plotted")
SPOT_WINDOW_MIN = _cfg.value("spotlight", "window_min")
SPOT_MARGIN = _cfg.value("spotlight", "margin_pts")
SETTLE = _cfg.value("side_change", "settle_readings")
SKIP_MIN = _cfg.value("side_change", "skip_min")
MIN_READINGS = _cfg.value("replay", "min_readings")

ALL_GROUPS = "all"
NAMES_MAX = 6           # put-led names spelled out; one more and it is five + a count
SKEW_STEP = 25


#############################################
# READING
#############################################

def points_of(series, rows_of):
    """The payload's ``series`` as ``points``. ``rows_of(series, symbol)`` is
    ``gamma._np_rows``, which drops every malformed row, so a bad symbol costs
    itself and never the page. A symbol with nothing usable is absent."""
    if not isinstance(series, dict):
        return {}
    out = {}
    for sym in series:
        if not isinstance(sym, str):
            continue
        rows = [(int(ts), float(row[1]), float(row[2])) for ts, row in rows_of(series, sym)]
        if rows:
            out[sym] = rows
    return out


def value(call, put, mode):
    """The plotted value of one reading: $M, or skew in percent. Skew is ``None``
    with no premium at all: there is no share to report."""
    if mode == "skew":
        total = call + put
        return None if total <= 0 else (call - put) / total * 100.0
    return (call - put) / 1e6


def _reading(row):
    ts, call, put = row
    return {"ts": ts, "call": call / 1e6, "put": put / 1e6,
            "net": value(call, put, "dollars"), "skew": value(call, put, "skew")}


def latest(points):
    """``{symbol: {"ts", "call", "put", "net", "skew"}}``: each last row."""
    return {sym: _reading(rows[-1]) for sym, rows in points.items() if rows}


#############################################
# WORDS
#############################################

def names_text(names):
    """``A, B and C``; past ``NAMES_MAX``, the first five and ``N more``."""
    names = list(names)
    if len(names) > NAMES_MAX:
        return f"{', '.join(names[:NAMES_MAX - 1])} and {len(names) - NAMES_MAX + 1} more"
    if len(names) < 2:
        return "".join(names)
    return f"{', '.join(names[:-1])} and {names[-1]}"


def headline(latest, baskets):
    """The page's conclusion: who leads, in how many symbols, and which do not.

    A basket is not counted: it is the sum of symbols that already are. A symbol
    at exactly zero is on neither side and leaves the total."""
    sided = {s: r for s, r in latest.items() if s not in baskets and r["net"]}
    if not sided:
        return {"title": ("Calls and puts are level" if latest
                          else "No premium collected yet"), "detail": ""}
    calls = [s for s in sided if sided[s]["net"] > 0]
    puts = [s for s in sided if sided[s]["net"] < 0]
    puts_win = len(puts) > len(calls)
    lead, rest = (puts, calls) if puts_win else (calls, puts)
    lead_word, rest_word = ("Puts", "Call") if puts_win else ("Calls", "Put")
    # The most one-sided first: the highest skew for calls, the lowest for puts.
    rest = sorted(rest, key=lambda s: sided[s]["skew"] or 0.0, reverse=puts_win)
    n = len(sided)
    return {"title": f"{lead_word} lead in {len(lead)} of {n} symbol{'' if n == 1 else 's'}",
            "detail": (f"{rest_word}-led: {names_text(rest)}." if rest
                       else f"No symbol is {rest_word.lower()}-led.")}


def money(v_millions, signed=True):
    """``+$1.02B``, ``+$433M``, ``−$18.2M``, ``+$920K``, ``$0``: three figures, as the
    page's design asks, not the app's two decimals (``fmt.money_short``)."""
    v = finite(v_millions)
    if v is None:
        return _fmt.NO_READING
    a = abs(v)
    if a < 0.0005:
        return "$0"
    sign = "−" if v < 0 else ("+" if signed else "")
    # Each limit is where ROUNDING reaches the next form, so 999.7 is $1.00B and
    # never $1000M.
    if a >= 999.5:
        return f"{sign}${a / 1000:,.2f}B"
    if a >= 99.95:
        return f"{sign}${a:.0f}M"
    if a >= 0.9995:
        return f"{sign}${a:.1f}M"
    return f"{sign}${a * 1000:.0f}K"


def percent(v):
    """A skew with its sign and one decimal: ``+59.3%``."""
    v = finite(v)
    return _fmt.NO_READING if v is None else f"{'−' if v < 0 else '+'}{abs(v):.1f}%"


def axis_label(v, mode):
    """An axis step: ``+75%`` in skew, ``$500M`` / ``−$200K`` in dollars."""
    if abs(v) < 1e-9:
        return "0"
    a = abs(v)
    if mode == "skew":
        return f"{'−' if v < 0 else '+'}{_fmt.plain(a)}%"
    n, unit = (a / 1000, "B") if a >= 1000 else (a, "M") if a >= 1 else (a * 1000, "K")
    return f"{'−' if v < 0 else ''}${n:.4g}{unit}"


#############################################
# THE BOARD, THE SPLIT, A PICK
#############################################

def board(groups, latest, selected, group):
    """The board's tables: one per group shown, highest skew first, a symbol
    with nothing collected last."""
    chosen = set(selected)
    out = []
    for g in groups:
        if group not in (ALL_GROUPS, g["key"]):
            continue
        rows = []
        for sym in g["symbols"]:
            r = latest.get(sym)
            rows.append({"symbol": sym, "skew": r["skew"] if r else None,
                         "net": r["net"] if r else None, "on": sym in chosen,
                         "has_data": r is not None})
        rows.sort(key=lambda r: (not r["has_data"], r["skew"] is None, -(r["skew"] or 0.0)))
        out.append({"label": g["label"], "rows": rows})
    return out


def split(latest, selected):
    """Calls against puts for each plotted symbol, most premium first."""
    out = []
    for sym in selected:
        r = latest.get(sym)
        if r is None:
            continue
        total = r["call"] + r["put"]
        out.append({"symbol": sym, "call": r["call"], "put": r["put"], "net": r["net"],
                    "call_share": r["call"] / total * 100.0 if total > 0 else None})
    out.sort(key=lambda r: -(r["call"] + r["put"]))
    return out


def toggle(selected, symbol, known):
    """``selected`` with ``symbol`` added or removed, in ``known`` order. An
    unknown symbol changes nothing, and neither does an add at the limit."""
    now = list(selected)
    if not isinstance(symbol, str) or symbol not in known:
        return now
    if symbol in now:
        return [s for s in now if s != symbol]
    if len(now) >= MAX_PLOTTED:
        return now
    return [s for s in known if s in now or s == symbol]


#############################################
# THE CHART'S SCALES
#############################################

def thin(pairs, most=90):
    """At most ``most`` of ``pairs``, evenly spread, the first and last kept."""
    n = len(pairs)
    if n <= most:
        return list(pairs)
    return [pairs[round(i * (n - 1) / (most - 1))] for i in range(most)]


def _stepped(lo, hi, step):
    first, last = math.floor(lo / step + 1e-9), math.ceil(hi / step - 1e-9)
    ticks = [round(k * step, 10) + 0.0 for k in range(first, last + 1)]
    return ticks[0], ticks[-1], ticks


def nice_axis(lo, hi, mode):
    """``(lo, hi, ticks)`` in round steps, zero always included: every 25 points
    of skew, or five to eight steps of 1 / 2 / 2.5 / 5 x 10^n dollars."""
    lo, hi = min(lo, 0.0), max(hi, 0.0)
    if mode == "skew":
        return _stepped(lo, hi if hi > lo else SKEW_STEP, SKEW_STEP)
    if hi <= lo:
        hi = 1.0
    power = 10.0 ** math.floor(math.log10((hi - lo) / 10))
    for scale in (1, 10, 100):
        for lead in (1, 2, 2.5, 5):
            got = _stepped(lo, hi, lead * power * scale)
            if len(got[2]) <= 8:
                return got
    return got


#############################################
# TIME: THE CLOSE, CHANGES OF SIDE, THE SPOTLIGHT
#############################################

def _date_of(ts):
    return _dt.datetime.fromtimestamp(ts, _CT).date()


def close_of(ts):
    """The epoch second the session of this sample's Central date closed, the
    early close on a half day; ``None`` for a time that cannot be read."""
    v = finite(ts)
    if v is None:
        return None
    try:
        return int(_mc.session_close_on(_date_of(v)).timestamp())
    except (OverflowError, OSError, ValueError):
        return None


def side_changes(pairs, settle=SETTLE, skip_min=SKIP_MIN):
    """``[(ts, side)]`` of :func:`settled_changes`."""
    return [(ts, side) for _i, ts, side in settled_changes(pairs, settle, skip_min)]


def settled_changes(pairs, settle=SETTLE, skip_min=SKIP_MIN):
    """``[(i, ts, side)]``: when the lead changed, ``side`` +1 for calls, -1 for
    puts. ``i`` is the reading that settled it: before that, nobody could know.

    A change counts once ``settle`` readings in a row are on the new side, and is
    stamped at the first of them. The first ``skip_min`` minutes, counted from the
    open or from the symbol's own first reading if that is later, are ignored."""
    if not pairs:
        return []
    first = pairs[0][0]
    start = max(first, _mc.regular_open_on(_date_of(first)).timestamp()) + skip_min * 60
    out, side, run, run_from, run_len = [], None, 0, None, 0
    for i, (ts, v) in enumerate(pairs):
        if ts < start or v is None:
            continue
        now = (v > 0) - (v < 0)
        if now == 0 or now == side:
            run_len = 0
            continue
        if run_len and now == run:
            run_len += 1
        else:
            run, run_from, run_len = now, ts, 1
        if run_len >= settle:
            if side is not None:
                out.append((i, run_from, now))
            side, run_len = now, 0
    return out


def first_on_current_side(pairs):
    """When the lead first came over to the side it is on now, or ``None``."""
    last = next((v for _ts, v in reversed(pairs) if v is not None), None)
    if not last:
        return None
    return next((ts for ts, side in side_changes(pairs) if side == (1 if last > 0 else -1)),
                None)


def _skew_move(rows, window_min):
    close = close_of(rows[-1][0])
    times = [r[0] for r in rows]
    end = max(bisect_right(times, close) - 1, 0) if close is not None else len(rows) - 1
    start = max(bisect_right(times, times[end] - window_min * 60) - 1, 0)
    a, b = (value(rows[i][1], rows[i][2], "skew") for i in (start, end))
    return None if a is None or b is None else abs(b - a)


def spotlight(points, selected, previous=None, window_min=SPOT_WINDOW_MIN,
              margin=SPOT_MARGIN):
    """The plotted symbol whose skew moved most over the last ``window_min``
    minutes of the session (never the flat hours after the close).

    ``previous`` keeps the light unless another has moved ``margin`` points more,
    so it does not hop from minute to minute."""
    moves = {}
    for sym in selected:
        move = _skew_move(points[sym], window_min) if points.get(sym) else None
        if move is not None:
            moves[sym] = move
    if not moves:
        return None
    best = max(moves, key=moves.get)            # a tie goes to the earlier symbol
    if previous in moves and moves[best] < moves[previous] + margin:
        return previous
    return best


#############################################
# REPLAY
#############################################

def _sig(v, digits=4):
    return None if v is None else float(f"{v:.{digits}g}")


def frames(points, baskets, step_min=2):
    """What replay shows, every ``step_min`` minutes: ``t`` (times), ``board``
    (``{symbol: [[skew, net] or None, ...]}``) and ``heads`` (``[index, title,
    detail]`` for each step where the wording changes).

    A symbol with no reading yet is ``None``. The last step is the latest reading
    exactly; the others keep a tenth of a point of skew and four significant
    digits of dollars, as much as is ever shown."""
    if not points:
        return {"t": [], "board": {}, "heads": []}
    first = min(rows[0][0] for rows in points.values())
    last = max(rows[-1][0] for rows in points.values())
    times = [*range(first, last, step_min * 60), last]
    seen = {}
    for sym, rows in points.items():
        stamps = [r[0] for r in rows]
        # as-of, so a symbol whose collection stopped keeps its last reading
        seen[sym] = [None if (i := bisect_right(stamps, t) - 1) < 0 else _reading(rows[i])
                     for t in times]
    heads = []
    for i in range(len(times)):
        head = headline({s: r[i] for s, r in seen.items() if r[i]}, baskets)
        if not heads or heads[-1][1:] != [head["title"], head["detail"]]:
            heads.append([i, head["title"], head["detail"]])
    end = len(times) - 1
    return {"t": times, "heads": heads, "board": {
        s: [r and ([r["skew"], r["net"]] if i == end
                   else [None if r["skew"] is None else round(r["skew"], 1),
                         _sig(r["net"])])
            for i, r in enumerate(readings)] for s, readings in seen.items()}}
